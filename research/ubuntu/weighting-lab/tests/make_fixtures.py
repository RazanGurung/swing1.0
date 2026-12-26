"""Builds the dashboard test fixtures by running the REAL engine against a SYNTHETIC Central ledger, public feeds and sibling snapshots.
    python tests/make_fixtures.py <output-dir>
Synthetic data only; nothing here reads a real ledger or feed."""
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import configuration as C  # noqa: E402
from tests import synth  # noqa: E402
from tests.test_netpaper import add_order, build_feeds, install_central_code  # noqa: E402

B = C.B


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def main(out):
    eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=33, signal=0.12))
    start = 1000
    synth.run_slots(eng, ledger, clock, start, 20, step_min=240)
    stamp = iso(clock["now"] + 400 * 3600_000)       # sibling engines publish continuously; a future stamp keeps the simulated clock inside their freshness limits
    t0 = B * (start - 3)
    labels = [dict(start_ms=t0 + k * B, available_ms=t0 + k * B, regime=("trend_up", "range", "high_volatility")[(k // 4) % 3]) for k in range(0, 160)]
    tax = dict(version="mri-taxonomy-1", regimes=["trend_up", "range", "high_volatility"])
    (paths.regime_dir).mkdir(parents=True, exist_ok=True)
    (paths.regime_dir / "labels.json").write_text(json.dumps(dict(schema_version=1, snapshot_id="s", generated_at=stamp, expires_at=stamp,
                                                                  data=dict(taxonomy=tax, assets=dict(BTC=dict(labels=labels), ETH=dict(labels=labels))))))
    paths.rehab_dir.mkdir(parents=True, exist_ok=True)
    (paths.rehab_dir / "models.json").write_text(json.dumps(dict(schema_version=1, generated_at=stamp, items=[
        dict(id="ml-direction-btc:combined", asset="BTC", family="ml", classification="REHABILITATION_ELIGIBLE"), dict(id="ml-direction-eth:price", asset="ETH", family="ml", classification="HEALTHY")])))
    (paths.rehab_dir / "candidates.json").write_text(json.dumps(dict(schema_version=1, generated_at=stamp, items=[
        dict(id="R-1", model_id="ml-direction-btc:combined", verdict="HISTORICAL_SCREEN_FAILED", status="CLOSED")])))
    paths.attribution_dir.mkdir(parents=True, exist_ok=True)
    (paths.attribution_dir / "model_findings.json").write_text(json.dumps(dict(schema_version=1, generated_at=stamp, data=dict(findings=[
        dict(member="price", asset="BTC", code="OVERCONFIDENT_IN_HIGH_VOLATILITY", severity="warning", n=42, detail="Confident forecasts lost more often than their probability implies")]))))
    eng.run("generate", force=True, trigger="manual")
    synth.run_slots(eng, ledger, clock, start + 20, 10, step_min=240)
    install_central_code(tmp)
    for i, s in enumerate(range(start + 2, start + 24)):
        for a in C.ASSETS:
            p = 0.62 if (i + (a == "ETH")) % 2 == 0 else 0.38
            entry = 100.0 + i
            add_order(ledger.db, a, s, p, entry, entry * (1.012 if i % 3 else 0.985))
    ledger.db.commit()
    build_feeds(paths, B * (start + 1), B * (start + 30), lambda c, t: 100.0 + (t - B * (start + 1)) / (B * 12) * 5.0)
    for _ in range(12):
        clock["now"] += 10 * 60_000
        eng.run("heavy", force=True, trigger="manual")
    clock["now"] += 10 * 60_000
    fresh = iso(clock["now"])
    for f in (paths.regime_dir / "labels.json", paths.rehab_dir / "models.json", paths.rehab_dir / "candidates.json", paths.attribution_dir / "model_findings.json"):
        doc = json.loads(f.read_text())
        doc["generated_at"] = fresh if "regime" not in str(f) else doc["generated_at"]
        f.write_text(json.dumps(doc))
    eng.run("cycle", force=True, trigger="manual")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("summary", "current", "reliability", "correlations", "regimes", "policies", "comparisons", "learning", "performance", "status", "incidents", "diagnostics", "netpaper", "integrations"):
        shutil.copyfile(paths.publish / f"{name}.json", out / f"{name}.json")
    ledger.close()
    eng.close()
    print("fixtures written to", out)


if __name__ == "__main__":
    main(sys.argv[1])
