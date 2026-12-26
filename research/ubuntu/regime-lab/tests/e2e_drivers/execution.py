"""Drive the REAL Entry and Exit engine with MRI's real labels: missing, available, then stale.
argv: lab_dir snap_dir out_json"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_common as X  # noqa: E402

lab, snap, out = sys.argv[1:4]
X.use_lab(lab)
from tests.synth import B, H, MIN, T0, Harness  # noqa: E402
from tests.synthmarket import ramp  # noqa: E402
from tests.test_engine import basic, drain  # noqa: E402

UP = {"BTC": ramp(50_000, 0.0015), "ETH": ramp(3_000, -0.001)}
res = {}


def dump(h, label):
    db = h.engine().db
    q = lambda sql, *a: [dict(r) for r in db.execute(sql, a)]
    status = json.loads((h.paths.publish / "status.json").read_text())["data"]
    res[label] = dict(
        regime_integration=status["integrations"]["regime"],
        decisions=q("SELECT policy_id, asset, start_ms FROM execution_decisions WHERE policy_id='exit_regime@1'"),
        simulations=q("SELECT policy_id, asset, start_ms, status, evidence, approximate, flags, leverage, entry_ms, exit_ms, exit_reason, provenance FROM simulations WHERE policy_id='exit_regime@1'"),
        other_simulations=q("SELECT COUNT(*) n FROM simulations WHERE policy_id<>'exit_regime@1'")[0]["n"],
        max_leverage=q("SELECT MAX(leverage) m FROM simulations")[0]["m"],
        runs=q("SELECT status FROM engine_runs"),
        opportunities=q("SELECT asset, start_ms, entry_at_ms FROM opportunities"),
    )


# 1. MRI absent
h = Harness(UP, t_end=T0 + 24 * B)
try:
    basic(h, (0, 3, 5, 6, 7))
    h.run("cycle", at=T0 + 11 * B)
    drain(h, T0 + 11 * B + 6 * MIN)
    dump(h, "missing")
finally:
    h.close()

# 2 and 3. MRI publishes, then stops for longer than the contract's freshness limit
h = Harness(UP, t_end=T0 + 24 * B)
try:
    basic(h, (0, 3, 5, 6, 7))
    t = T0 + 11 * B
    res["published_key"] = X.publish_latest(snap, h.paths.regime_dir, t)
    h.run("cycle", at=t)
    drain(h, t + 6 * MIN)
    dump(h, "available")
    s0 = T0 // B
    for a, p in (("BTC", 0.6), ("ETH", 0.4)):
        h.ledger.add(h.market, a, s0 + 10, p=p)
    t2 = T0 + 11 * B + 13 * H + 30 * MIN          # > 12 h after the last publication; MRI published nothing since
    h.run("cycle", at=t2)
    drain(h, t2 + 6 * MIN)
    dump(h, "stale")
    res["stale_clock"] = t2
finally:
    h.close()
Path(out).write_text(json.dumps(res), encoding="utf-8")
