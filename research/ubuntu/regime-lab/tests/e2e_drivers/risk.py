"""Drive the REAL Risk, Leverage and Capital engine with MRI's real labels: missing, available, then stale.
argv: lab_dir snap_dir out_json scenario(missing|available_then_stale)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_common as X  # noqa: E402

lab, snap, out, scenario = sys.argv[1:5]
X.use_lab(lab)
import configuration as C  # noqa: E402
from tests import synth  # noqa: E402

B = 14_400_000
res = dict(scenario=scenario, phases={})


def settle(h, runs=3):
    for _ in range(runs):
        h.clock["now"] += 60_000
        h.run("light")


def dump(h, label):
    db = h.engine().db
    q = lambda sql, *a: [dict(r) for r in db.execute(sql, a)]
    res["phases"][label] = dict(
        policies=q("SELECT policy_id, kind, role FROM risk_policies"),
        context=q("SELECT ref, recorded_ms, body FROM external_context WHERE kind='regime'"),
        opportunities=q("SELECT asset, start_ms, entry_at_ms FROM opportunities"),
        decisions=q("SELECT policy_id, asset, start_ms, registered_ms, leverage, margin_usd, provenance, explanation FROM shadow_decisions"),
        incidents=q("SELECT kind, ref, detail FROM incidents"),
        runs=q("SELECT status FROM engine_runs"),
        regime_health=q("SELECT status, detail FROM source_health WHERE source LIKE '%regime%'"),
    )


h = synth.Harness()
try:
    last = h.populate(14, start_slot=500, edge=0.02, vol=0.004)
    h.clock["now"] = last + 3_600_000
    if scenario == "available_then_stale":
        res["published_key"] = X.publish_latest(snap, h.paths.regime_dir, h.clock["now"])
    settle(h)
    dump(h, "first")
    if scenario == "available_then_stale":
        # Later opportunities arrive while MRI has stopped publishing for far longer than the contract's 12 hours.
        last2 = h.populate(6, start_slot=700, seed=9, edge=0.02, vol=0.004)
        h.clock["now"] = last2 + 3_600_000
        settle(h)
        dump(h, "stale")
    res["max_leverage"] = max(d["leverage"] for ph in res["phases"].values() for d in ph["decisions"])
    res["ceiling"] = C.MAX_LEVERAGE
finally:
    h.close()
Path(out).write_text(json.dumps(res), encoding="utf-8")
