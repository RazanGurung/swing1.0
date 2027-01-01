"""Recorded-decision paired replay of Central against Fusion: DIAGNOSTIC ONLY, and the consumer of the executor's `claim` hook.

Ported from the deployed paired workspace (`correction-shadow-f43e4ce/paired_v1.py`, recovered reference copy) with these deliberate changes and nothing else:
  * its output folder is this lab's own state (`<state>/paired`), not a private sandbox, and every result is also recorded once in the existing `ev_memory` store (kind PAIRED_REPLAY);
  * its asserts became explicit refusals that return a status (asserts vanish under `python -O`);
  * it reads Central's ledger and Fusion's database through the same bounded, read-only paths the rest of this lab uses.
The logic of the replay is otherwise the deployed logic: a PARTICIPATION question whose cell names engine CENTRAL/FUSION or policy central/primary@1 is answered from the decisions both engines
actually RECORDED, never from a re-simulation, and never from invented Central history or trade pricing.

What it is not
  * It is never prospective evidence and never a promotion input. Every document carries evidence RECORDED_DECISION_REPLAY_ONLY, promotion_eligible false, training_eligible false, profit null.
  * It does not close, fail or count an attempt against a question: the generic executor leaves a claimed question OPEN (autonomy.run `claim`).
  * Off unless the operator switch `<state>/paired_replay.enabled` exists, and only in OBSERVE_ONLY with autonomy enabled."""
import hashlib
import json
import subprocess
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import store as ST

B = 14_400_000
SWITCH = "paired_replay.enabled"
KIND = "PAIRED_REPLAY"


OWNER_FILE = "paired_replay.owner"
OWNERS = ("LEGACY_PRIVATE", "INTEGRATED", "DISABLED")


def owner(paths):
    """Who owns paired replay for this state directory. LEGACY_PRIVATE (the private correction workspace, the deployed owner) is the default when no owner file exists, so the upgrade never changes the owner on its own.
    Unreadable or unknown content is DISABLED: an ambiguous owner must run nothing. Exactly one implementation may own a question; this is the single place that decides."""
    f = getattr(paths, "state", None)
    if not f:
        return "DISABLED"
    p = Path(f) / OWNER_FILE
    if not p.is_file():
        return "LEGACY_PRIVATE"
    try:
        v = p.read_text(encoding="utf-8").strip()
    except OSError:
        return "DISABLED"
    return v if v in OWNERS else "DISABLED"


def enabled(paths):
    """The integrated implementation acts only when it is the declared owner AND the operator switch exists."""
    f = getattr(paths, "state", None)
    return bool(f) and owner(paths) == "INTEGRATED" and (Path(f) / SWITCH).is_file()


def ownership(paths):
    """Read-only report for the dashboard: the declared owner, the switch, and how many result documents each implementation has produced. Derived from files, never from source presence."""
    f = Path(getattr(paths, "state", "") or "")
    root = f / "paired"
    legacy = integrated = 0
    if root.is_dir():
        for p in root.glob("*.json"):
            if p.name.startswith("link-"):
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get("implementation") == "INTEGRATED":
                integrated += 1
            elif isinstance(d, dict) and d.get("evidence") == "RECORDED_DECISION_REPLAY_ONLY":
                legacy += 1
    return dict(owner=owner(paths), integrated_switch=bool(f) and (f / SWITCH).is_file(), active=enabled(paths), legacy_results=legacy, integrated_results=integrated,
                handover="changing the owner requires an explicit handover with reconciliation (PAIRED_REPLAY_OWNERSHIP.md); results already produced by the other owner are adopted, never recomputed")


def handles(q):
    return q.get("scan") == "PARTICIPATION" and q.get("cell") in ([["engine", "CENTRAL"]], [["engine", "FUSION"]], [["policy", "central"]], [["policy", "primary@1"]])


def unique(rows):
    out = {}
    for d in rows:
        k = (d["asset"], d["slot"])
        if k in out:
            raise ValueError("ambiguous identity")
        out[k] = d
    return out


def frozen(c, f):
    target = (f["slot"] + 2) * B
    return (c["target_ms"] == target == f["target_ms"] and all(target - B <= x < target for x in (c["decided_ms"], f["decided_ms"], f["registered_ms"]))
            and f["policy_id"] == "primary@1" and f["provenance"] == "PROSPECTIVE_SHADOW" and f["action"] in ("TRADE", "NO_TRADE"))


_CENTRAL = """import sys,json,sqlite3
sys.path.insert(0,sys.argv[1])
import central as C
from pathlib import Path
p=Path(sys.argv[2]).resolve()
def sig():
 st=p.stat()
 if st.st_size>33554432 or any(f.exists() and f.stat().st_size for f in [Path(str(p)+x) for x in ('-wal','-journal')]):raise RuntimeError('busy or oversize ledger')
 return st.st_ino,st.st_size,st.st_ctime_ns
s=sig()
db=sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True)
out=[]
for a,i,at,body in db.execute("select c,i,at,body from decisions order by i desc,c limit 512"):
 d=json.loads(body)
 hist=[(json.loads(b)['inputs'],y) for b,y in db.execute('select body,y from decisions where c=? and scored<=? and i+4<=? order by i desc limit 120',(a,at,at//C.B))]
 inputs=d['inputs']
 r=C.decide(inputs,hist)
 ok=all(r[k]==d.get(k) for k in ['samples','decision','p','ml','structure']) and all(C.B*(i+1)<=v['issued']<=at for v in inputs.values())
 t=(i+2)*C.B
 orders=db.execute("select status from orders where model='Central' and coin=? and start=?",(a,t)).fetchall()
 if len(orders)>1:raise ValueError('duplicate order')
 out.append(dict(asset=a,slot=i,target_ms=t,decided_ms=at,decision=d['decision'],p=d['p'],verified=ok,status=orders[0][0] if orders else 'unrecorded'))
db.close()
if sig()!=s:raise RuntimeError('ledger changed')
print(json.dumps(out,allow_nan=False))"""


def load_central(src, path):
    """A process boundary keeps Central's imports separate from Fusion's."""
    return json.loads(subprocess.check_output([sys.executable, "-IBS", "-c", _CENTRAL, str(Path(src) / "central-lab"), str(path)], timeout=15))


def summarize(cs, fs, kit):
    c, f = unique(cs), unique(fs)
    counts = Counter(central_only=len(c.keys() - f.keys()), fusion_only=len(f.keys() - c.keys()))
    matrix, orders, blocks, failed = Counter(), Counter(), Counter(), Counter()
    gap, traces, accepted = [], [], []
    proto = kit.fusion_protocol()
    for k in sorted(c.keys() & f.keys()):
        a, b = c[k], f[k]
        if not a["verified"] or not frozen(a, b):
            counts["excluded"] += 1
            continue
        sig = a["decision"] in ("long", "short")
        trade = b["action"] == "TRADE"
        matrix[str(int(sig)) + str(int(trade))] += 1
        counts["matched"] += 1
        if trade:
            accepted.append(b)
        if not sig or trade:
            continue
        gap.append(b)
        orders[a["status"]] += 1
        blocks[b["no_trade_reason"]] += 1
        r = kit.correction.decision_path(b, {}, proto)
        failed.update([x["name"] for x in r["original"] if x["passes"] is False])
        traces.append(dict(id=b["decision_id"], central=a["decision"], central_probability=a["p"], fusion_probability=b["p_fused"], order=a["status"], first=b["no_trade_reason"], gates=r["original"],
                           central_available_at_fusion=a["decided_ms"] <= b["decided_ms"]))
    return dict(counts=dict(counts), matrix_central_signal_fusion_action=dict(matrix), orders=dict(orders), first=dict(blocks), failed=dict(failed), traces=traces), gap, accepted


def alternatives(kit, gap, accepted):
    if not gap:
        return []
    proto = kit.fusion_protocol()
    defaults = {**kit.economics_core.DEFAULTS, **proto["policies"]["primary@1"]}
    bounds = kit.tunable_bounds()
    step = proto["learning"]["max_step_fraction"]
    out = []
    for key, sign in [("cost_scale", -1), ("shrink_k", -1), ("calib_slope", 1), ("min_edge", -1), ("win_scale", 1), ("loss_scale", -1)]:   # independent one-factor challenges; a gate crossing is never a fill
        old = defaults.get(key)
        if not old or key not in bounds:
            continue
        lo, hi = bounds[key]
        new = round(max(lo, min(hi, old * (1 + sign * step))), 6)
        if old == new:
            continue
        change = {key: [old, new]}
        classify = lambda ds, change=change: dict(Counter(kit.correction.decision_path(d, change, proto)["classification"] for d in ds))
        out.append(dict(change=change, gap=classify(gap), existing_trades=classify(accepted)))
    return out


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _save(p, data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False)
    if p.exists():
        if p.read_text() != raw:
            raise RuntimeError("changed evidence")
    else:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(raw)
        tmp.replace(p)


def run(ctl, mode=None, A=None, F=None):
    """One idempotent pass. Returns a status dict and never raises into the controller. `A` and `F` are the autonomy and follow-up modules (passed in to avoid an import cycle)."""
    from . import autonomy as A_, followup as F_
    A, F = A or A_, F or F_
    if not enabled(ctl.paths):
        return dict(enabled=False)
    if ctl.mode() != "OBSERVE_ONLY" or not A.enabled(ctl.db):
        return dict(enabled=True, status="REFUSED", reason="paired replay runs only in OBSERVE_ONLY with autonomy enabled")
    try:
        qs, status = A.published_questions(ctl.paths)
        if status.get("status") != "OK":
            return dict(enabled=True, status="UNAVAILABLE", reason=str(status)[:160])
        ids = sorted(q["question_id"] for q in qs if handles(q))
        if not ids:
            return dict(enabled=True, status="NOTHING_TO_DO", questions=0)
        cs = load_central(ctl.paths.home, ctl.paths.central_ledger)
        with closing(F.FV._open(ctl.paths.fusion_db)) as db:
            fs = [dict(r) for r in db.execute("select * from fusion_decisions where portfolio_id='fusion-primary' order by slot desc,asset limit 512")]
        for b in fs:
            if isinstance(b["stages"], str):
                b["stages"] = json.loads(b["stages"])
        kit = F.kit_for(ctl.paths)
        root = Path(ctl.paths.state) / "paired"
        root.mkdir(parents=True, exist_ok=True)
        # Adoption: a result document the private implementation already produced for exactly these questions is adopted, never recomputed (no duplicate experiment, no double accounting).
        for link in sorted(root.glob("link-*.json")):
            try:
                ld = json.loads(link.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(ld, dict) and ld.get("implementation") != "INTEGRATED" and set(ids) <= set(ld.get("questions", [])) and (root / (str(ld.get("source", "")) + ".json")).is_file():
                ST.remember(ctl.db, ctl.now, KIND, str(ld["source"])[:16], "ADOPTED_LEGACY", "result already produced by the private implementation; adopted, not recomputed", None, None, ",".join(ids)[:200])
                return dict(enabled=True, status="ADOPTED_LEGACY", questions=len(ids), source=str(ld["source"])[:10])
        key = _digest([Path(__file__).read_text(), cs, fs])
        path = root / (key + ".json")
        parents = [x for x, in ctl.db.execute("select experiment_id from ev_experiment_requests where source_question_id in (" + ",".join("?" for _ in ids) + ") order by experiment_id", ids)]
        if path.exists():
            doc = json.loads(path.read_text())
            if doc["source"] != key:
                raise RuntimeError("wrong source")
            state = "unchanged"
        else:
            doc, gap, accepted = summarize(cs, fs, kit)
            if not doc["counts"].get("matched"):
                return dict(enabled=True, status="NO_VERIFIED_PAIRS", questions=len(ids))
            doc.update(source=key, implementation="INTEGRATED", evidence="RECORDED_DECISION_REPLAY_ONLY", promotion_eligible=False, training_eligible=False, profit=None, alternatives=alternatives(kit, gap, accepted))
            _save(path, doc)
            state = "tested"
        _save(root / ("link-" + _digest([key, ids, parents]) + ".json"), dict(questions=ids, previous_attempts=parents, source=key, result_digest=_digest(doc), implementation="INTEGRATED"))
        ST.remember(ctl.db, ctl.now, KIND, key[:16], state.upper(), f"{doc['counts'].get('matched', 0)} verified pairs; diagnostic only, never prospective evidence", None, None, ",".join(ids)[:200])
        return dict(enabled=True, status=state.upper(), questions=len(ids), matched=doc["counts"].get("matched", 0), alternatives=len(doc["alternatives"]), source=key[:10])
    except Exception as e:  # noqa: BLE001 - a diagnostic never stops the controller; the reason is reported
        return dict(enabled=True, status="ERROR", reason=f"{type(e).__name__}: {str(e)[:160]}")
