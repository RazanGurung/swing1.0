"""Adaptive historical learning: competing correction methods, strictly past-only method selection, committed before every evaluation block, scored on the same rows for every method.

What makes it credible rather than flattering
  * Method selection for block b uses scores of blocks <= b-2 only (a block's outcomes are not all matured when the next block starts), never the block being evaluated.
  * The chosen method and the digest of its training data are committed (immutable) BEFORE the block is scored. A resumed run that would change a committed value stops.
  * Training stops `gap` slots before the block starts (overlapping outcome horizons are purged).
  * The incumbent is scored on exactly the same rows and is always an eligible choice; with no credible evidence the selector keeps it.
  * The best method per block in hindsight is reported only as an UPPER BOUND, never as an achievable result.
  * The protected holdout is refused at the source: no row at or after `sealed_from` is ever read, and the refusal is recorded.
Evidence class of every number produced here is HISTORICAL_RECONSTRUCTION (V1's recorded forecasts) or HISTORICAL_WALK_FORWARD; none of it can satisfy the prospective promotion requirements."""
import json
import math
import statistics

from ..config import dump, digest
from . import methods as M
from . import evidence as EVD


class HoldoutViolation(Exception):
    """A request for rows that belong to the protected holdout."""


class ProtocolBreach(Exception):
    """A resumed run would change evidence that was committed before its outcomes were known."""


DEFAULTS = dict(width=42, gap=16, warmup_blocks=1, min_select_blocks=4, z=1.0, reduce_after=2, suspend_after=4, cooldown_blocks=12, retire_after_suspensions=2, edge_min=0.02)


# ---- sources ---------------------------------------------------------------------------------------------------------------------------------------------------------------------
class ListSource:
    """Blocks from an in-memory list: [(start_slot, [rows])]. Used by tests and by any producer that already has rows."""

    def __init__(self, blocks):
        self._blocks = blocks

    def blocks(self):
        return self._blocks


class CampaignBatches:
    """Read-only reader for the V1 campaign's batch files (`<first slot>.json` with a `scores` list). Nothing is written, nothing is trained on; only its recorded forecasts and outcomes are read."""

    def __init__(self, directory):
        from pathlib import Path
        self.dir = Path(directory)

    def blocks(self):
        out = []
        for f in sorted((x for x in self.dir.glob("[0-9]*.json") if x.stem.isdigit()), key=lambda x: int(x.stem)):
            doc = json.loads(f.read_text(encoding="utf-8"))
            rows = [dict(slot=int(s["slot"]), asset=s["asset"], p=float(s["p"]), up=int(s["up"]), regime=s.get("regime")) for s in doc.get("scores", []) if s.get("p") is not None and s.get("up") is not None]
            out.append((int(f.stem), rows))
        return out


class Guarded:
    """Refuses every row at or after `sealed_from`. The refusal itself is evidence, so the caller records it."""

    def __init__(self, source, sealed_from):
        self.source, self.sealed = source, sealed_from
        self.refused = []

    def blocks(self):
        out = []
        for start, rows in self.source.blocks():
            if self.sealed is not None and start >= self.sealed:
                self.refused.append(start)
                continue
            if self.sealed is not None and any(r["slot"] >= self.sealed for r in rows):
                self.refused.append(start)
                continue
            out.append((start, rows))
        return out


# ---- metrics ---------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _ll(p, y):
    p = min(1 - 1e-9, max(1e-9, p))
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def score(rows, preds, edge_min):
    n = len(rows)
    if not n:
        return dict(n=0)
    b = sum((r["up"] - q) ** 2 for r, q in zip(rows, preds)) / n
    out = dict(n=n, brier=b, logloss=sum(_ll(q, r["up"]) for r, q in zip(rows, preds)) / n, directional=sum(1 for r, q in zip(rows, preds) if (q >= 0.5) == (r["up"] == 1)) / n,
               mean_p=sum(preds) / n, mean_up=sum(r["up"] for r in rows) / n)
    for a in sorted({r["asset"] for r in rows}):
        idx = [i for i, r in enumerate(rows) if r["asset"] == a]
        out["brier_" + a] = sum((rows[i]["up"] - preds[i]) ** 2 for i in idx) / len(idx)
        out["n_" + a] = len(idx)
    if all("pnl_long" in r and "pnl_short" in r for r in rows):               # ECONOMIC PROXY, not Fusion's decision: a declared edge rule over the same opportunities
        pnl = [(r["pnl_long"] if q > 0.5 else r["pnl_short"]) for r, q in zip(rows, preds) if abs(q - 0.5) >= edge_min]
        out["economic_proxy"] = dict(trades=len(pnl), net=sum(pnl), wins=sum(1 for x in pnl if x > 0), losses=sum(1 for x in pnl if x <= 0), gross_win=sum(x for x in pnl if x > 0), gross_loss=-sum(x for x in pnl if x < 0))
    return out


def _se(xs):
    return statistics.stdev(xs) / math.sqrt(len(xs)) if len(xs) > 1 else float("inf")


def _state(improvements, cfg):
    """Replays the status machine over the (block, improvement) history it is given and returns (status, consecutive_failures, suspensions). Deterministic; the history is whatever the caller allows."""
    status, fails, susp, since = "ACTIVE", 0, 0, 0
    for _, imp in improvements:
        if status == "SUSPENDED":
            since += 1
            if since >= cfg["cooldown_blocks"] and susp < cfg["retire_after_suspensions"]:
                status, fails, since = "PROBATION", 0, 0
            continue
        if status == "RETIRED":
            continue
        fails = fails + 1 if imp < 0 else 0
        if imp >= 0 and status in ("REDUCED", "PROBATION") and fails == 0:
            status = "ACTIVE" if status == "REDUCED" else "PROBATION"
        if fails >= cfg["suspend_after"] or (status == "PROBATION" and fails >= 2):
            susp += 1
            status, since = ("RETIRED" if susp >= cfg["retire_after_suspensions"] else "SUSPENDED"), 0
        elif fails >= cfg["reduce_after"] and status == "ACTIVE":
            status = "REDUCED"
    return status, fails, susp


def select(history, cfg, complexity=M.COMPLEXITY):
    """history: {method_id: [(block, improvement_vs_incumbent)]} restricted to blocks the caller allows. Returns (method_id, evidence). The incumbent is chosen unless some eligible method has a
    positive lower confidence bound for its mean improvement over at least `min_select_blocks` blocks."""
    ev, best = {}, ("incumbent", 0.0)
    for m, imps in history.items():
        if m == "incumbent":
            continue
        st, fails, susp = _state(imps, cfg)
        xs = [x for _, x in imps]
        lb = (statistics.mean(xs) - cfg["z"] * _se(xs)) if len(xs) >= cfg["min_select_blocks"] else None
        ev[m] = dict(status=st, blocks=len(xs), mean=(statistics.mean(xs) if xs else None), lower_bound=lb, consecutive_failures=fails, suspensions=susp)
        if st in ("SUSPENDED", "RETIRED") or lb is None or lb <= 0:
            continue
        if lb > best[1] + 1e-12 or (abs(lb - best[1]) <= 1e-12 and best[0] != "incumbent" and complexity.get(m, 9) < complexity.get(best[0], 9)):
            best = (m, lb)
    return best[0], dict(chosen=best[0], lower_bound=best[1], methods=ev, rule="highest positive lower bound of the mean paired Brier improvement over blocks <= b-2; otherwise the incumbent")


# ---- the experiment --------------------------------------------------------------------------------------------------------------------------------------------------------------
def run(db, now, kit, source, experiment_id, *, sealed_from=None, cfg=None, methods=None, evidence_class="HISTORICAL_RECONSTRUCTION", max_blocks=None):
    """Processes every block it has not yet committed, in order. Idempotent and resumable: a committed block is verified, not recomputed differently. Returns the summary dictionary."""
    cfg = dict(DEFAULTS, **(cfg or {}))
    if cfg["width"] <= cfg["gap"]:
        raise ValueError("the block width must exceed the purge gap so that one block of lag is enough for outcomes to mature")
    M.bind(kit)
    economics_protocol = json.loads((kit.economics_dir / "protocols" / "economics_protocol_v1.json").read_text(encoding="utf-8"))
    ctx = dict(kit=kit, economics_protocol=economics_protocol)
    reg = methods or M.registry()
    guard = Guarded(source, sealed_from)
    blocks, integrity = EVD.clean(guard.blocks())
    EVD.record(db, experiment_id, integrity, now)
    for start in guard.refused:
        _ins(db, "INSERT OR IGNORE INTO ev_exposure(experiment_id,range_start,range_end,role,purpose,at_ms) VALUES(?,?,?,?,?,?)", (experiment_id, start, start + cfg["width"], "HOLDOUT_REFUSED", "refused at the source", now))
    history, done = [], 0
    per_block = {}                                                    # block -> {method_id: score}
    for k, (start, rows) in enumerate(blocks):
        rows = sorted(rows, key=lambda r: (r["slot"], r["asset"]))
        if k < cfg["warmup_blocks"]:
            history.extend(rows)
            _ins(db, "INSERT OR IGNORE INTO ev_exposure(experiment_id,range_start,range_end,role,purpose,at_ms) VALUES(?,?,?,?,?,?)", (experiment_id, start, start + cfg["width"], "TRAINING", "warm-up block observed before any rule", now))
            continue
        if max_blocks is not None and done >= max_blocks:
            break
        cutoff = start - cfg["gap"]
        train = [r for r in history if r["slot"] < cutoff]
        fitted = {m.id: m.fit(train, ctx) for m in reg}
        tdigest = digest([[r["slot"], r["asset"], r["up"], round(r["p"], 12)] for r in train])
        scores_before = _scores(db, experiment_id, k, start, cfg)
        chosen, selection = select(scores_before, cfg)
        pdig = digest([chosen, fitted[chosen]])
        cid = f"X-{digest([experiment_id, start])[:16]}"
        old = db.execute("SELECT method_id,training_digest,params FROM ev_commitments WHERE experiment_id=? AND block=?", (experiment_id, start)).fetchone()
        if old:
            if old["method_id"] != chosen or old["training_digest"] != tdigest or digest([chosen, json.loads(old["params"])]) != pdig:
                raise ProtocolBreach(f"block {start}: a committed method, training set or parameter set would change")
        else:
            db.execute("INSERT INTO ev_commitments VALUES(?,?,?,?,?,?,?,?,?,?,?)", (cid, experiment_id, start, chosen, dump(fitted[chosen]), tdigest, max((r["slot"] for r in train), default=None), len(train), dump(selection), evidence_class, now))
        for mid, e in selection["methods"].items():
            if e["status"] != "ACTIVE":
                _ins(db, "INSERT OR IGNORE INTO ev_method_events(experiment_id,method_id,status,reason,at_ms,detail) VALUES(?,?,?,?,?,?)", (experiment_id, mid, e["status"], "paired improvement history over blocks allowed by the lag rule", start, dump(e)))
        _ins(db, "INSERT OR IGNORE INTO ev_exposure(experiment_id,range_start,range_end,role,purpose,at_ms) VALUES(?,?,?,?,?,?)",
             (experiment_id, min((r["slot"] for r in train), default=start), max((r["slot"] for r in train), default=start), "TRAINING", f"fit for block {start}", now))
        _ins(db, "INSERT OR IGNORE INTO ev_exposure(experiment_id,range_start,range_end,role,purpose,at_ms) VALUES(?,?,?,?,?,?)", (experiment_id, start, start + cfg["width"], "EVALUATION", "first and only evaluation of this block", now))
        # ---- only now the block's outcomes are used ------------------------------------------------------------------------------------------------------------------------------
        preds = {m.id: [m.apply(fitted[m.id], r) for r in rows] for m in reg}
        by_method = {mid: score(rows, p, cfg["edge_min"]) for mid, p in preds.items()}
        by_method["__selector__"] = by_method[chosen]
        for mid, sc in by_method.items():
            _ins(db, "INSERT OR IGNORE INTO ev_block_scores VALUES(?,?,?,?,?,?)", (experiment_id, start, mid, sc.get("n", 0), dump(sc), now))
        per_block[start] = by_method
        history.extend(rows)
        done += 1
    out = summarize(db, experiment_id, cfg, evidence_class)
    out["evidence_integrity"] = EVD.counts(integrity)
    return out


def _ins(db, sql, args):
    db.execute(sql, args)


def _scores(db, experiment_id, k, start, cfg):
    """Paired improvement of every method over the incumbent, for blocks that STARTED at least two blocks before this one only."""
    limit = start - 2 * cfg["width"]
    rows = db.execute("SELECT block,method_id,metrics FROM ev_block_scores WHERE experiment_id=? AND block<=? ORDER BY block", (experiment_id, limit)).fetchall()
    inc = {r["block"]: json.loads(r["metrics"]) for r in rows if r["method_id"] == "incumbent"}
    out = {}
    for r in rows:
        if r["method_id"] in ("incumbent", "__selector__"):
            continue
        m = json.loads(r["metrics"])
        if r["block"] in inc and m.get("n"):
            out.setdefault(r["method_id"], []).append((r["block"], inc[r["block"]]["brier"] - m["brier"]))
    return out


def summarize(db, experiment_id, cfg, evidence_class):
    from . import improvement as IMP
    rows = db.execute("SELECT block,method_id,metrics FROM ev_block_scores WHERE experiment_id=? ORDER BY block", (experiment_id,)).fetchall()
    blocks = sorted({r["block"] for r in rows})
    by = {}
    for r in rows:
        by.setdefault(r["method_id"], {})[r["block"]] = json.loads(r["metrics"])
    commits = {r["block"]: dict(method=r["method_id"], n_train=r["n_train"]) for r in db.execute("SELECT block,method_id,n_train FROM ev_commitments WHERE experiment_id=?", (experiment_id,))}
    return IMP.summarize(by, blocks, commits, cfg, evidence_class)
