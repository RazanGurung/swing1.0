"""Bridge used by the cross-engine lifecycle test in fusion-lab/tests. It runs THIS engine's real code in its own process (so the engines' identically named modules never clash):

    python -B tests/e2e_bridge.py publish <home> <now> <proposal_id> <question_id> <param> <from> <to>
    python -B tests/e2e_bridge.py sync    <home> <now>

`publish` registers a synthetic recurring-pattern research question and its proposal in a throw-away evaluation database under <home>/decision-evaluation, then writes the research
inbox with the real publisher. `sync` runs the real lineage synchronisation against the Fusion database under <home>/fusion-lab and prints every proposal's ledger as JSON."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import database as D  # noqa: E402
import engine as E  # noqa: E402
import lineage as L  # noqa: E402
import publish  # noqa: E402
from configuration import canonical  # noqa: E402


def engine(home, now):
    home = Path(home)
    return E.Engine(home / "decision-evaluation", home, clock=lambda: int(now))


def do_publish(home, now, pid, qid, param, a, b, source="CENTRAL"):
    eng = engine(home, now)
    source = str(source).upper()
    key = f"conservatism|{source}"
    pat = "P-" + hashlib.sha256(key.encode()).hexdigest()[:16]
    with D.tx(eng.db):
        eng.db.execute("INSERT OR IGNORE INTO patterns(pattern_id,kind,engine,asset,context,policy_version,key,state,occurrence_count,independent_count,impact_usd,conclusion,first_ms,last_ms,body) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pat, "CONSERVATISM", source, None, None, None, key, "CANDIDATE_EXPLANATION", 26, 26, None, "INSUFFICIENT_EVIDENCE", int(now), int(now), "{}"))
        body = dict(question_id=qid, kind="CONSERVATISM_SIGNAL", recurring_pattern=dict(pattern_id=pat, key=key, independent=26), proposed_explanation="rejected opportunities were profitable",
                    expires_after_days=60, required_evidence="matched independent opportunities and prospective weeks", validation_protocol="existing lifecycle")
        eng.db.execute("INSERT OR IGNORE INTO research_questions VALUES(?,?,?,?,?,?,?,?)", (qid, pat, int(now), "OPEN", "dig-" + qid, 26, None, canonical(body)))
        eng.db.execute("INSERT OR IGNORE INTO correction_proposals VALUES(?,?,?,?,?,?,?,?,?,?)", (pid, qid, "fusion", "THRESHOLD_OR_PENALTY", canonical({param: [float(a), float(b)]}), 1, int(now), "PROPOSED", None, "{}"))
    eng.paths.publish.mkdir(parents=True, exist_ok=True)
    print(json.dumps(dict(published=publish.inbox(eng, int(now), eng.paths.publish))))


def do_sync(home, now):
    eng = engine(home, now)
    out = L.sync(eng, int(now))
    ids = [r[0] for r in eng.db.execute("SELECT proposal_id FROM correction_proposals ORDER BY created_ms,proposal_id")]
    print(json.dumps(dict(sync=out, ledgers={i: L.ledger(eng, i) for i in ids}, standing={i: L.standing(L.current_state(eng.db, i)) for i in ids},
                          verified=L.verified_autonomous_corrections(eng), findings=L.findings(eng, int(now)))))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "publish":
        do_publish(*sys.argv[2:10])
    elif cmd == "sync":
        do_sync(*sys.argv[2:4])
