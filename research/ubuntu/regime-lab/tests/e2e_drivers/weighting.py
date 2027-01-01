"""Drive the REAL Dynamic Model Weighting engine through a synthetic Central ledger while MRI's real labels appear, then go stale.
argv: lab_dir snap_dir out_json start_slot n_slots label_from_slot label_until_slot"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_common as X  # noqa: E402

lab, snap, out, start, n, lab_from, lab_until = sys.argv[1], sys.argv[2], sys.argv[3], *map(int, sys.argv[4:8])
X.use_lab(lab)
import configuration as C  # noqa: E402
from tests import synth  # noqa: E402

B = C.B
eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=33, signal=0.05))
t = start * B + B + 1_800_000
end = t + n * B
ledger.next_slot = {a: start for a in ledger.assets}
phase_times = dict(first_label=(lab_from + 1) * B + 1_800_000, last_label=(lab_until + 1) * B + 1_800_000)
published = []
runs = failures = 0
while t <= end:
    clock["now"] = t
    ledger.advance(t, first_slot=start)
    key = X.publish_latest(snap, paths.regime_dir, t, not_before=phase_times["first_label"], not_after=phase_times["last_label"])
    published.append([t, key])
    r = eng.run("cycle", False, "timer")
    runs += 1
    failures += 0 if r.get("status") == "COMPLETED" else 1
    t += B
db = eng.db
q = lambda sql, *a: [dict(r) for r in db.execute(sql, a)]
res = dict(
    runs=runs, failures=failures, phase=phase_times, published=published,
    policies=q("SELECT policy_id, kind, role, created_ms FROM weighting_policies"),
    regimes=q("SELECT g.asset, g.slot, g.regime, g.taxonomy, g.label_start_ms, g.label_available_ms, g.recorded_ms, g.provenance, o.at_ms FROM observation_regimes g JOIN observations o ON o.asset=g.asset AND o.slot=g.slot"),
    decisions=q("SELECT s.policy_id, s.asset, s.slot, s.registered_ms, s.fallback, s.mode, s.action, s.p_combined FROM shadow_decisions s JOIN weighting_policies w USING(policy_id) WHERE w.kind='regime_conditioned'"),
    incidents=q("SELECT kind, ref, detail, first_ms, last_ms FROM incidents WHERE ref='regime'"),
    observations=q("SELECT COUNT(*) n FROM observations")[0]["n"],
    modes=[r["mode"] for r in q("SELECT DISTINCT mode FROM shadow_decisions")],
)
Path(out).write_text(json.dumps(res), encoding="utf-8")
ledger.close()
eng.close()
