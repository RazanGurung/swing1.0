"""Atomic, versioned JSON snapshots under ~/jev-lab/research/runtime/regime/. The dashboard and the three sibling engines read ONLY these files.

labels.json is the regime-v1 contract the sibling adapters already implement (taxonomy + per-asset labels with start_ms / available_ms / regime). The other files are
richer, dashboard-facing documents. manifest.json is written last and is the commit marker; every file of one publication carries the same generated_at, so a reader can
detect a half-written publication. Re-publishing never changes a label's available_ms, so an old classification can never look newly observed."""
import hashlib
import json
import os

import configuration as C
import database as D
import resources
import transitions as T

SCHEMA = 1


def iso(ms):
    import datetime
    return None if ms is None else datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(x):
    return x if isinstance(x, (int, float)) and x == x and abs(x) != float("inf") else None


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    json.loads(raw)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(raw, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return hashlib.sha256(raw.encode()).hexdigest(), len(raw)


def envelope(name, data, now, proto, freshness):
    fresh = proto["publishing"]["freshness_ms"]
    return dict(schema_version=SCHEMA, snapshot_id=hashlib.sha256(f"{name}|{now}".encode()).hexdigest()[:20], generated_at=iso(now), expires_at=iso(now + fresh), mode=C.MODE,
                production_activation=False, banner="SHADOW RESEARCH ONLY - NO ACTIVE TRADING INFLUENCE", source_freshness=freshness, data=data)


def labels_doc(eng):
    cap = eng.proto["publishing"]["max_labels_per_asset"]
    assets = {}
    for asset in C.ASSETS:
        rows = eng.db.execute("SELECT classification_start_ms, classification_available_ms, confirmed_regime FROM regime_classifications WHERE asset=? AND algorithm_id=? ORDER BY open_ms DESC LIMIT ?",
                              (asset, eng.incumbent, cap)).fetchall()
        assets[asset] = dict(labels=[dict(start_ms=r[0], available_ms=r[1], regime=r[2]) for r in reversed(rows)])
    return dict(taxonomy=dict(version=eng.taxonomy, regimes=C.regime_names(eng.proto)), assets=assets,
                note="label.start_ms is when the described 4h period starts (the close of the classified candle); available_ms is when that candle, and every candle the features used, had first been observed. "
                     "'unknown' is an explicit abstention: a consumer must not carry an earlier label across it.")


def _current(eng, bars, analysis):
    out = {}
    cross = analysis.get("cross_asset") or {}
    for asset in C.ASSETS:
        r = eng.db.execute("SELECT * FROM regime_classifications WHERE asset=? AND algorithm_id=? ORDER BY open_ms DESC LIMIT 1", (asset, eng.incumbent)).fetchone()
        if not r:
            out[asset] = dict(available=False, reason="no classification yet")
            continue
        d = dict(r)
        for k in ("alternatives", "evidence_for", "evidence_against", "secondary"):
            d[k] = json.loads(d[k])
        fc = {row[0]: dict(p_change=row[1], method=row[2], n_durations=row[3]) for row in eng.db.execute(
            "SELECT horizon_bars,p_change,method,n_durations FROM regime_transition_forecasts WHERE asset=? AND algorithm_id=? AND issued_open_ms=?", (asset, eng.incumbent, d["open_ms"]))}
        age = eng.now - d["classification_available_ms"]
        d["timestamps"] = {k: d.pop(k) for k in ("source_open_ms", "source_close_ms", "source_observed_ms", "feature_available_ms", "classification_start_ms", "classification_available_ms", "registered_ms")}
        d["age_ms"] = age
        d["stale"] = age > 2 * C.B + eng.proto["prospective_eligibility_ms"]
        d["transition_forecasts"] = fc
        d["available"] = True
        out[asset] = d
    return dict(assets=out, cross_asset=analysis.get("cross_asset_latest") or dict(correlation=None, alignment=None, reason="not computed"))


def _timeline(eng, bars):
    out = {}
    for asset in C.ASSETS:
        px = {b["open_ms"]: b["close"] for b in bars.get(asset, [])[-1200:]}
        rows = eng.db.execute("SELECT open_ms, confirmed_regime, raw_regime, confidence, provenance FROM regime_classifications WHERE asset=? AND algorithm_id=? ORDER BY open_ms DESC LIMIT 1000",
                              (asset, eng.incumbent)).fetchall()
        out[asset] = dict(points=[dict(t=r[0], close=px.get(r[0]), regime=r[1], raw=r[2], confidence=_num(r[3]), prov="P" if r[4] == "PROSPECTIVE" else "H") for r in reversed(rows)],
                          transitions=[dict(t=r[0], frm=r[1], to=r[2], kinds=json.loads(r[3]), delay_bars=r[4], prov=r[5]) for r in eng.db.execute(
                              "SELECT confirmed_open_ms, from_regime, to_regime, kinds, delay_bars, provenance FROM regime_transitions WHERE asset=? AND algorithm_id=? ORDER BY confirmed_open_ms DESC LIMIT 120", (asset, eng.incumbent))][::-1])
    return dict(assets=out, legend=dict(P="prospective: classified in real time", H="historical reconstruction"), price_note="close prices are read from the existing candle store for charting only")


def _gaps(bars):
    out = {}
    for asset, b in bars.items():
        miss = []
        for x, y in zip(b, b[1:]):
            if y["open_ms"] - x["open_ms"] > C.B:
                miss.append(dict(after_open_ms=x["open_ms"], missing_bars=(y["open_ms"] - x["open_ms"]) // C.B - 1))
        out[asset] = miss[-20:]
    return out


def publish(eng, bars, analysis, mode):
    now, proto = eng.now, eng.proto
    out = eng.paths.publish
    out.mkdir(parents=True, exist_ok=True)
    latest = max((b[-1]["observed_ms"] for b in bars.values() if b), default=None)
    fresh = dict(candles_latest_observed=iso(latest), engine_generated=iso(now), analysis_generated=iso(analysis.get("generated_ms")))
    docs = {}
    docs["labels"] = labels_doc(eng)
    docs["current"] = _current(eng, bars, analysis)
    docs["timeline"] = _timeline(eng, bars)
    prov = dict(eng.db.execute("SELECT provenance, COUNT(*) FROM regime_classifications WHERE algorithm_id=? GROUP BY 1", (eng.incumbent,)).fetchall())
    st = analysis.get("status") or dict(status="INSUFFICIENT_EVIDENCE", reason="the heavy analysis has not completed yet", prospective_weeks=0.0,
                                         required_weeks=proto["evaluation"]["prospective_weeks_for_validation"], statuses=list(C.STATUSES))
    docs["summary"] = dict(engine=dict(software=C.SOFTWARE_VERSION, algorithm=eng.incumbent, taxonomy=eng.taxonomy, protocol=proto["protocol"], protocol_sha256=eng.proto_sha),
                           evidence_classes=dict(PROSPECTIVE=prov.get("PROSPECTIVE", 0), HISTORICAL_RECONSTRUCTION=prov.get("HISTORICAL_RECONSTRUCTION", 0),
                                                 INDEPENDENTLY_VALIDATED=eng.db.execute("SELECT COUNT(*) FROM regime_reviews WHERE status='VALIDATED_IMPROVEMENT'").fetchone()[0]),
                           conclusion=st, current={a: {k: v for k, v in docs["current"]["assets"][a].items() if k in ("confirmed_regime", "raw_regime", "confidence", "confidence_kind", "stale", "bars_in_regime", "stability")}
                                                   for a in C.ASSETS},
                           note="Historical reconstruction is never counted as prospective evidence, and neither is independently validated until a frozen review says so.")
    docs["transitions"] = dict(matrix=analysis.get("matrix"), durations=analysis.get("durations"), recent=analysis.get("recent_transitions"),
                               summary={a: (r.get("ALL") or {}).get("transitions") for a, r in (analysis.get("reports") or {}).items()},
                               calibration={a: (r.get("ALL") or {}).get("transition_forecasts") for a, r in (analysis.get("reports") or {}).items()},
                               note="false transition = a confirmed change reverted within %d bars; detection delay = bars between the first raw label and its confirmation" % proto["transitions"]["false_transition_within_bars"])
    docs["forecasts"] = dict(latest={a: docs["current"]["assets"][a].get("transition_forecasts") for a in C.ASSETS}, calibration=docs["transitions"]["calibration"],
                             note="forecasts are stored before their outcome is known; they estimate the probability that the confirmed regime changes within the horizon (in 4h bars)")
    ds = analysis.get("downstream") or {}
    docs["performance"] = dict(central_trades_by_regime=ds.get("central_trades"), note="Central's own settled results, unmodified, grouped by the label available at entry. Cells below the minimum sample are unavailable, not zero.")
    docs["model-context"] = dict(models_by_regime=ds.get("models"), baseline="Brier skill against a 50/50 forecast", note="from settled observations recorded by the weighting engine; joined with the causal label rule")
    docs["risk-context"] = dict(central_leverage_by_regime=ds.get("risk_context"), leverage_ceiling=C.MAX_LEVERAGE,
                                note="context only: it describes what Central did and how it ended in each regime. It recommends nothing and never exceeds the 20x ceiling because it issues no leverage.")
    docs["execution-context"] = dict(trades=ds.get("execution_context"), note="regime changes are listed only if they were observable before the exit; MFE/MAE and exit-policy comparisons belong to the execution engine and are not duplicated here")
    mem = [dict(r) for r in eng.db.execute("SELECT * FROM regime_learning_memory ORDER BY count DESC LIMIT 40")]
    kinds = [dict(r) for r in eng.db.execute("SELECT kind, provenance, COUNT(*) n FROM regime_mistakes GROUP BY 1,2")]
    chs = [dict(r) for r in eng.db.execute("SELECT a.algorithm_id, a.params, a.role, a.stage, c.stage AS challenger_stage, c.reason, c.updated_ms FROM regime_algorithms a LEFT JOIN regime_challengers c USING(algorithm_id) ORDER BY a.created_ms")]
    for c in chs:
        c["params"] = json.loads(c["params"])
    exps = [dict(r) for r in eng.db.execute("SELECT experiment_id, algorithm_id, family, stage, outcome, p_value, p_adjusted, created_ms, proposal FROM regime_experiments ORDER BY created_ms DESC LIMIT 100")]
    docs["learning"] = dict(mistakes_by_kind=kinds, memory=mem, algorithms=chs, recent_round=analysis.get("challengers"),
                            incidents=[dict(r) for r in eng.db.execute("SELECT at_ms, kind, asset, detail FROM regime_incidents ORDER BY incident_id DESC LIMIT 30")],
                            note="a validated challenger is only RECORDED as awaiting publication approval; the published incumbent does not change by itself")
    docs["experiments"] = dict(experiments=exps, max_active_challengers=proto["learning"]["max_active_challengers"])
    docs["evaluation"] = dict(status=st, reports=analysis.get("reports"), rules=proto["evaluation"]["status_rules"], thresholds=proto["evaluation"]["improvement"])
    docs["versions"] = dict(algorithms=chs, taxonomy=dict(version=eng.taxonomy, regimes=C.regime_names(proto)), protocol=dict(name=proto["protocol"], sha256=eng.proto_sha))
    docs["integrations"] = dict(engines=ds.get("integrations"), contract="regime-v1", note="a stage is true only when the consumer's own published snapshot says so; adapters existing in code are never reported as operational")
    runs = [dict(r) for r in eng.db.execute("SELECT run_id, started_ms, finished_ms, status, mode, trigger_source, summary, error FROM engine_runs ORDER BY run_id DESC LIMIT 20")]
    tasks = [dict(r) for r in eng.db.execute("SELECT * FROM task_state")]
    sh = [dict(r) for r in eng.db.execute("SELECT * FROM source_health")]
    docs["health"] = dict(runs=runs, tasks=tasks, sources=sh, resources=resources.sample(eng.paths.root), missing_intervals=_gaps(bars),
                          incidents_open=eng.db.execute("SELECT COUNT(*) FROM regime_incidents").fetchone()[0], database=dict(path_exists=eng.paths.db.exists(), size_mb=round(eng.paths.db.stat().st_size / 1e6, 3)),
                          last_publication=iso(now), mode=mode)
    index = {}
    for name, data in docs.items():
        if name == "labels":
            doc = envelope(name, data, now, proto, fresh)
        else:
            doc = envelope(name, data, now, proto, fresh)
        digest, size = _write(out / f"{name}.json", doc)
        if size > proto["publishing"]["max_file_bytes"]:
            raise RuntimeError(f"{name}.json exceeds the contract size limit")
        index[f"{name}.json"] = dict(sha256=digest, bytes=size)
    manifest = dict(files=index, generated_at=iso(now), snapshot_ids={n: hashlib.sha256(f'{n}|{now}'.encode()).hexdigest()[:20] for n in docs})
    _write(out / "manifest.json", envelope("manifest", manifest, now, proto, fresh))
    return dict(files=len(index) + 1)
