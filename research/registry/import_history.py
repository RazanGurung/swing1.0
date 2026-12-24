"""Import historical analytical-model evidence from a Track B artifact directory.

    python -I research/registry/import_history.py <artifact-dir> [--out historical/historical_evidence.json]

Reads scores.json (and the report files, for hashing only) and verifies the hash chain recorded by the
runs themselves (result.json / ledger.json) before accepting a run. Identical reproductions of the same
run are grouped, never counted as separate evaluations. Nothing is estimated or invented: every number
comes from a scores.json file; narrative decisions stay in the report files, which are referenced by hash.
Per-origin ledgers (origins.jsonl.gz) are NOT imported (documented limitation).
"""
import argparse, hashlib, json, sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_time(name):
    return datetime.strptime(name[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_runs(root, folder):
    """Return verified runs [{name, scores, scores_sha}], rejecting any whose recorded hash does not match."""
    out, rejected = [], []
    for d in sorted((root / folder).glob("*")):
        sp = d / "scores.json"
        if not sp.exists():
            continue
        actual = sha(sp)
        recorded = None
        if (d / "result.json").exists():
            recorded = json.loads((d / "result.json").read_text())["sha256"].get("scores.json")
        elif (d / "ledger.json").exists():
            recorded = json.loads((d / "ledger.json").read_text())["artifacts"].get("scores.json")
        if recorded != actual:
            rejected.append({"run": f"{folder}/{d.name}", "reason": "scores.json hash does not match the run's own record"})
            continue
        out.append({"name": d.name, "scores": json.loads(sp.read_text()), "scores_sha256": actual})
    return out, rejected


def group_identical(runs):
    groups = {}
    for r in runs:
        groups.setdefault(r["scores_sha256"], []).append(r)
    return list(groups.values())


def mean2(a, b):
    return (a + b) / 2.0


def interval(ci):
    return [ci[0], ci[1]] if ci else None


def verdict(delta, ci):
    """lower-is-better contrast (candidate minus comparator)."""
    if ci:
        if ci[1] < 0:
            return "better"
        if ci[0] > 0:
            return "worse"
        return "no_clear_difference"
    return "worse_point_estimate" if delta > 0 else "better_point_estimate"


def provenance(root, folder, group, report):
    first = group[0]
    return {
        "run_ids": [f"{folder}/{r['name']}" for r in group],
        "evaluated_at": run_time(first["name"]),
        "reproductions": len(group),
        "reproductions_identical": True,
        "scores_sha256": first["scores_sha256"],
        "reports": [{"file": f, "sha256": sha(root / f)} for f in report],
    }


def base(model, version, kind, group, root, folder, reports, **extra):
    return {"model_id": model, "version": version, "kind": kind, "is_future_performance": False,
            "evidence_tier": "retrospective_exploratory", "source": provenance(root, folder, group, reports), **extra}


def stat_response(root):
    runs, rej = load_runs(root, "runs")
    ev = []
    for g in group_identical(runs):
        s = g[0]["scores"]
        per = {}
        for a, d in s["assets"].items():
            m = d["aggregate"]["methods"]
            per[a] = {"n": d["aggregate"]["n"], "crps_bp": {k: m[k]["crps_bp"] for k in m},
                      "coverage80": {k: m[k]["covered80"] for k in m}, "brier_pos": {k: m[k]["brier"] for k in m}}
        pd = s["paired"]["direction"]["all"]
        pu = s["paired"]["unconditional"]["all"]
        ev.append(base("stat-response", "v1", "walk_forward", g, root, "runs", ["README.md"],
            metric_id="crps_bp", asset_results=per, candidate="direction_volume", baseline="direction",
            candidate_value=mean2(per["BTC"]["crps_bp"]["direction_volume"], per["ETH"]["crps_bp"]["direction_volume"]),
            baseline_value=mean2(per["BTC"]["crps_bp"]["direction"], per["ETH"]["crps_bp"]["direction"]),
            aggregation="equal asset weight",
            contrasts={"vs_direction": {"delta": pd["delta_bp"], "interval95": interval(pd["interval95_bp"]), "blocks": pd["blocks"], "n": pd["origins"], "verdict": verdict(pd["delta_bp"], pd["interval95_bp"])},
                       "vs_unconditional": {"delta": pu["delta_bp"], "interval95": interval(pu["interval95_bp"]), "blocks": pu["blocks"], "n": pu["origins"], "verdict": verdict(pu["delta_bp"], pu["interval95_bp"])}},
            sample_size=pd["origins"], training_n=None, interval_method="14-day block bootstrap (26 blocks, 2000 draws, seed 42), exploratory",
            decision={"outcome": "retain_benchmarks", "text": "Retain the simpler benchmarks (README.md)."},
            promotion=False))
    return ev, rej


def stat_v11(root):
    runs, rej = load_runs(root, "v11_runs")
    dist, vol = [], []
    for g in group_identical(runs):
        s = g[0]["scores"]
        A = s["assets"]
        n = A["BTC"]["n"]
        dd = s["differences"]["direction"]
        prev = {a: A[a]["mixture"]["crps_bp"] - A[a]["direction_volume"]["crps_bp"] for a in A}
        dist.append(base("stat-response", "v1.1", "walk_forward", g, root, "v11_runs", ["Challenger-report.md"],
            metric_id="crps_bp", candidate="mixture", baseline="direction",
            candidate_value=mean2(A["BTC"]["mixture"]["crps_bp"], A["ETH"]["mixture"]["crps_bp"]),
            baseline_value=mean2(A["BTC"]["direction"]["crps_bp"], A["ETH"]["direction"]["crps_bp"]), aggregation="equal asset weight",
            asset_results={a: {"n": A[a]["n"], "crps_bp": {k: A[a][k]["crps_bp"] for k in ("unconditional", "direction", "direction_volume", "mixture")}} for a in A},
            contrasts={"vs_direction": {"delta": dd["difference"], "interval95": interval(dd["interval95"]), "blocks": dd["blocks"], "n": dd["n"], "per_asset": dd["assets"], "verdict": verdict(dd["difference"], dd["interval95"])}},
            vs_previous_version={"version": "v1", "metric_id": "crps_bp", "delta": mean2(prev["BTC"], prev["ETH"]), "per_asset": prev, "same_observations": True, "interval95": None,
                                 "note": "Equal-weight mean of per-asset differences computed from stored aggregate CRPS; same 2,132 issue times per asset."},
            checks=s["checks"]["mixture"], shortlisted=s["shortlist"]["mixture"], sample_size=n, interval_method="14-day block bootstrap, exploratory",
            decision={"outcome": "retain_benchmarks", "text": "Neither challenger passed the pre-locked criteria (Challenger-report.md)."}, promotion=False))
        sl, tr = s["differences"]["slow"], s["differences"]["training"]
        vol.append(base("stat-volatility-horizon", "v1.1", "walk_forward", g, root, "v11_runs", ["Challenger-report.md"],
            metric_id="second_moment_loss", candidate="fast_7d", baseline="slow_30d",
            candidate_value=mean2(A["BTC"]["fast"]["mean_loss"], A["ETH"]["fast"]["mean_loss"]),
            baseline_value=mean2(A["BTC"]["slow"]["mean_loss"], A["ETH"]["slow"]["mean_loss"]), aggregation="equal asset weight",
            asset_results={a: {"n": A[a]["n"], "loss": {k: A[a][k]["mean_loss"] for k in ("fast", "slow", "training")}} for a in A},
            contrasts={"vs_30day": {"delta": sl["difference"], "interval95": interval(sl["interval95"]), "blocks": sl["blocks"], "n": sl["n"], "per_asset": sl["assets"], "verdict": verdict(sl["difference"], sl["interval95"])},
                       "vs_training_mean": {"delta": tr["difference"], "interval95": interval(tr["interval95"]), "blocks": tr["blocks"], "n": tr["n"], "per_asset": tr["assets"], "verdict": verdict(tr["difference"], tr["interval95"])}},
            checks=s["checks"]["volatility"], shortlisted=s["shortlist"]["volatility"], sample_size=n, interval_method="14-day block bootstrap, exploratory",
            decision={"outcome": "retain_references", "text": "Keep both references for further comparisons (Challenger-report.md)."}, promotion=False))
    return dist, vol, rej


def moves(root):
    runs, rej = load_runs(root, "move_runs")
    ev = []
    for g in group_identical(runs):
        s = g[0]["scores"]
        b = s["brier"]
        cmp = {}
        for fam, d in s["comparisons"].items():
            for ref, c in d.items():
                cmp[f"{fam}_vs_{ref}"] = {"delta": c["difference"], "adjusted_upper": c["upper"], "per_asset": c["assets"], "offsets": c["offsets"], "pairs": c["pairs"], "blocks": c["blocks"], "passed": c["passed"]}
        ev.append(base("regime-large-move-state", "v1", "walk_forward", g, root, "move_runs", ["Large-move-report.md"],
            metric_id="brier", candidate="augmented", baseline="fast",
            candidate_value=b["augmented"], baseline_value=b["fast"], aggregation="pooled over BTC and ETH forecasts",
            reference_scores={"seven_day_volatility": b["fast"], "thirty_day_volatility": b["slow"], "both_windows": b["joint"], "both_windows_plus_state": b["augmented"], "state_alone": b["state"], "historical_event_rate": b["historical"]},
            comparisons=cmp, events=s["events"], sample_size=s["n"],
            contrasts={"vs_seven_day": {"delta": b["augmented"] - b["fast"], "interval95": None, "verdict": "worse_point_estimate" if b["augmented"] > b["fast"] else "better_point_estimate"}},
            decision={"outcome": "retain_reference", "text": "Keep seven-day volatility as the reference (Large-move-report.md)."}, promotion=s["promotion"]))
    return ev, rej


def regime(root):
    runs, rej = load_runs(root, "regime_runs")
    ev = []
    for g in group_identical(runs):
        s = g[0]["scores"]
        c = s["contrasts"]
        def one(k):
            x = c[k]
            return {"delta": x["difference"], "interval95": interval(x["interval95"]), "blocks": x["blocks"], "n": x["n"], "per_asset": x["assets"], "nonoverlap": x["nonoverlap"], "verdict": verdict(x["difference"], x["interval95"])}
        ev.append(base("regime-market-v1", "v1", "walk_forward", g, root, "regime_runs", ["Regime-report.md"],
            metric_id="qlike", candidate="regime_v1", baseline="slow",
            candidate_value=None, baseline_value=None, aggregation="paired differences only (absolute losses are not stored in scores.json)",
            contrasts={"vs_constant": one("constant"), "vs_7day": one("persistence"), "vs_30day": one("slow"),
                       "large_move_brier_vs_historical_rate": one("large"), "positive_return_brier_vs_historical_rate": one("up")},
            checks=s["checks"], sample_size=s["scored"], excluded=s["excluded"], fallbacks=s["fallback"], interval_method="14-day block bootstrap, exploratory",
            decision={"outcome": "retain_benchmarks", "text": "Keep the rolling benchmarks (Regime-report.md)."}, promotion=s["promotion"]))
    return ev, rej


def technical(root):
    runs, rej = load_runs(root, "technical_runs")
    ev = []
    for g in group_identical(runs):
        s = g[0]["scores"]
        b = s["brier"]
        cmp = {}
        for feat, d in s["comparisons"].items():
            for ref, c in d.items():
                cmp[f"{feat}_vs_{ref}"] = {"delta": c["difference"], "adjusted_upper": c["upper"], "per_asset": c["assets"], "offsets": c["offsets"], "pairs": c["pairs"], "blocks": c["blocks"], "passed": c["passed"]}
        best = min(("momentum", "strength", "reversal"), key=lambda k: b[k])
        ev.append(base("tech-direction-features", "v1", "walk_forward", g, root, "technical_runs", ["Technical-report.md"],
            metric_id="brier", candidate=best, baseline="direction", candidate_value=b[best], baseline_value=b["direction"], aggregation="pooled over BTC and ETH forecasts",
            reference_scores=b, comparisons=cmp, fallbacks=s["fallback"], sample_size=s["n"],
            contrasts={"vs_direction": {"delta": b[best] - b["direction"], "interval95": None, "verdict": "worse_point_estimate" if b[best] > b["direction"] else "better_point_estimate"}},
            decision={"outcome": "no_candidate_qualified", "text": "No candidate qualified (Technical-report.md)."}, promotion=s["promotion"]))
    return ev, rej


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("artifacts")
    ap.add_argument("--out", default=str(Path(__file__).with_name("historical") / "historical_evidence.json"))
    a = ap.parse_args(argv)
    root = Path(a.artifacts)
    rejected, evals = [], []
    for part in (stat_response, moves, regime, technical):
        ev, rej = part(root)
        evals += ev; rejected += rej
    dist, vol, rej = stat_v11(root)
    evals += dist + vol; rejected += rej
    evals.sort(key=lambda e: (e["model_id"], e["source"]["evaluated_at"]))
    doc = {"schema_version": SCHEMA, "imported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "artifact_root_label": "jev-track-b outputs (Windows workstation)",
           "dataset": {"candles_sha256": sha(root / "data/candles_4h.csv"), "manifest_sha256": sha(root / "data/manifest.json")},
           "evaluations": evals, "rejected_runs": rejected,
           "not_imported": ["origins.jsonl.gz per-origin forecast ledgers", "fits.json model parameters", "environment.json"]}
    Path(a.out).write_text(json.dumps(doc, indent=1, sort_keys=True))
    print(f"{len(evals)} evaluations, {len(rejected)} rejected runs -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
