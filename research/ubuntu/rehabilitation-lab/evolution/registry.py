"""Explicit experiment identity and measurable research pauses.

Eight things are kept apart because conflating them is what made the old filter either block legitimate reconsideration or let a new
timestamp pass as a new experiment:
  configuration identity  config_hash                      what is being tried
  experiment identity     experiment_id                    this configuration, for this hypothesis and context, in this reconsideration epoch
  evidence identity       evidence_digest, labeled_total   which observations existed
  training cutoff         training_cutoff_ms               recorded, never part of the identity
  evaluation period       historical_backtests (immutable) recorded where it is measured
  parent model version    parent_version
  regime context          regime_key
  research hypothesis     hypothesis_key
The epoch only advances when the research memory records a justified reconsideration, so a timestamp alone can never create an experiment."""
import json
import math

from configuration import DAY
from knowledge import memory
from stats import digest


def hypothesis_key(weakness_code, strategy, config_hash):
    return digest([weakness_code, strategy, config_hash])[:20]


def evidence_digest(model_id, version, labeled_total, last_slot):
    return digest([model_id, version, labeled_total, last_slot])[:20]


def next_epoch(db, model_id, parent_version, config_hash, hyp_key, regime_key):
    n = db.execute("SELECT count(*) FROM experiment_registry WHERE model_id=? AND parent_version=? AND config_hash=? AND hypothesis_key=? "
                   "AND regime_key=?", (model_id, parent_version, config_hash, hyp_key, regime_key)).fetchone()[0]
    return n


def register(db, now, *, candidate_id, model_id, parent_version, config_hash, weakness_code, strategy, regime_key, labeled_total, last_slot,
             training_cutoff_ms, origin, proposal_id=None, epoch=None):
    hk = hypothesis_key(weakness_code, strategy, config_hash)
    ep = next_epoch(db, model_id, parent_version, config_hash, hk, regime_key) if epoch is None else epoch
    eid = "X-" + digest([model_id, parent_version, config_hash, hk, regime_key, ep])[:16]
    db.execute("INSERT OR IGNORE INTO experiment_registry(experiment_id,candidate_id,model_id,parent_version,config_hash,hypothesis_key,regime_key,"
               "epoch,evidence_digest,labeled_total,training_cutoff_ms,origin,proposal_id,created_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (eid, candidate_id, model_id, parent_version, config_hash, hk, regime_key, ep,
                evidence_digest(model_id, parent_version, labeled_total, last_slot), labeled_total, training_cutoff_ms, origin, proposal_id, now))
    return eid


# ---- research pauses --------------------------------------------------------------------------------------------------------
def reconsideration_condition(labeled_total):
    g = memory.RETEST_EVIDENCE_GROWTH
    need = None
    if labeled_total:
        need = max(int(math.ceil(labeled_total * g)), labeled_total + memory.RETEST_MIN_NEW_OPPS)
    return dict(labeled_total_at_least=need, or_elapsed_days=memory.RETEST_AFTER_DAYS,
                or_regime_context_changes="only when both contexts are recorded in the same vocabulary",
                or_new_approved_intervention_for_the_diagnosis=True,
                basis=f"evidence growth x{g} and at least {memory.RETEST_MIN_NEW_OPPS} new labeled observations, or {memory.RETEST_AFTER_DAYS} days")


def open_pause(db, now, model_id, version, reason_class, reason, labeled_total):
    pid = "P-" + digest([model_id, version, reason_class, labeled_total])[:14]
    db.execute("INSERT OR IGNORE INTO research_pauses VALUES(?,?,?,?,?,?,?,?)",
               (pid, model_id, version, reason_class, reason, labeled_total, json.dumps(reconsideration_condition(labeled_total), sort_keys=True), now))
    return pid


def active_pause(db, model_id, version, labeled_total, now):
    """The latest pause for this model version while its measurable condition is unmet, else None."""
    row = db.execute("SELECT * FROM research_pauses WHERE model_id=? AND version=? ORDER BY opened_ms DESC, pause_id DESC LIMIT 1",
                     (model_id, version)).fetchone()
    if row is None:
        return None
    cond = json.loads(row["reconsideration"])
    need = cond.get("labeled_total_at_least")
    if need is not None and labeled_total is not None and labeled_total >= need:
        return None
    if now - row["opened_ms"] >= cond["or_elapsed_days"] * DAY:
        return None
    left = (need - labeled_total) if (need is not None and labeled_total is not None) else None
    return dict(pause_id=row["pause_id"], reason_class=row["reason_class"], reason=row["reason"], opened_ms=row["opened_ms"], condition=cond,
                labeled_total_at_opening=row["labeled_total"], observations_still_needed=left,
                days_remaining=max(0.0, (cond["or_elapsed_days"] * DAY - (now - row["opened_ms"])) / DAY))
