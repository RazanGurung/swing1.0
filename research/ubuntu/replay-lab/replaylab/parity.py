"""Historical-to-Live parity verification. INDEPENDENT of the replay learning, correction and improvement code: this module imports none of them and reads its tolerances and gates only
from the frozen protocol (whose sha256 is recorded with every run). A learning engine therefore cannot change a threshold or certify its own accuracy.

Mode A  market-data parity     historical observations against the originally live-collected ones, field by field (exact where the field must match exactly).
Mode B  recorded-input parity  re-run the decision procedure on the exact inputs JEV originally had, and compare every stage with what JEV recorded. Missing inputs or a different
                               code/model/parameter version make the case UNVERIFIABLE; current weights are never substituted.
Mode C  source-replay fidelity original live result vs recorded-input replay vs historical-source replay: separates a replay implementation defect from a historical-data limit.

There is deliberately no single parity score. Findings are classified, carry their expected and observed values, the earliest divergent stage and the affected model and decision, and
each research capability has its own gate. A critical mismatch quarantines every capability that depends on the stage it occurred in."""
import math
from collections import Counter, defaultdict

from . import config as C

CLASSES = ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE", "MARKET_DATA_MISMATCH", "SOURCE_MISMATCH", "TIMESTAMP_MISMATCH", "OBSERVATION_DELAY", "REVISION_DIFFERENCE", "MODEL_VERSION_MISMATCH",
           "INITIAL_STATE_MISMATCH", "FEATURE_MISMATCH", "PREDICTION_MISMATCH", "DECISION_MISMATCH", "REJECTION_REASON_MISMATCH", "EXECUTION_MISMATCH", "LEVERAGE_MISMATCH", "PORTFOLIO_MISMATCH",
           "INSUFFICIENT_EVIDENCE", "UNVERIFIABLE")
STAGES = ("market_data", "forecast", "decision", "leverage", "execution", "portfolio")
SEVERITY = {c: i for i, c in enumerate(("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE", "OBSERVATION_DELAY", "INSUFFICIENT_EVIDENCE", "UNVERIFIABLE", "REVISION_DIFFERENCE", "TIMESTAMP_MISMATCH",
                                         "SOURCE_MISMATCH", "MODEL_VERSION_MISMATCH", "INITIAL_STATE_MISMATCH", "MARKET_DATA_MISMATCH", "FEATURE_MISMATCH", "PREDICTION_MISMATCH", "REJECTION_REASON_MISMATCH",
                                         "DECISION_MISMATCH", "LEVERAGE_MISMATCH", "EXECUTION_MISMATCH", "PORTFOLIO_MISMATCH"))}
NOT_COMPARABLE = ("INSUFFICIENT_EVIDENCE", "UNVERIFIABLE")
STAGE_OF = {"MARKET_DATA_MISMATCH": "market_data", "SOURCE_MISMATCH": "market_data", "TIMESTAMP_MISMATCH": "market_data", "OBSERVATION_DELAY": "market_data", "REVISION_DIFFERENCE": "market_data",
            "FEATURE_MISMATCH": "forecast", "PREDICTION_MISMATCH": "forecast", "MODEL_VERSION_MISMATCH": "forecast", "INITIAL_STATE_MISMATCH": "decision", "DECISION_MISMATCH": "decision",
            "REJECTION_REASON_MISMATCH": "decision", "LEVERAGE_MISMATCH": "leverage", "EXECUTION_MISMATCH": "execution", "PORTFOLIO_MISMATCH": "portfolio"}


def _rel(a, b):
    try:
        return abs(a - b) / abs(a) if a else (0.0 if a == b else None)
    except TypeError:
        return None


def finding(stage, classification, subject, expected=None, observed=None, refs=None, first_stage=None, model=None, decision=None, impact=None, cause=None, evidence=None):
    if classification not in CLASSES:
        raise ValueError(f"unknown parity class {classification!r}")
    absd = abs(expected - observed) if isinstance(expected, (int, float)) and isinstance(observed, (int, float)) and not isinstance(expected, bool) else None
    return dict(stage=stage, classification=classification, subject=subject, expected=expected, observed=observed, abs_diff=absd, rel_diff=_rel(expected, observed) if absd is not None else None,
                source_refs=refs or [], earliest_divergent_stage=first_stage, affected_model=model, affected_decision=decision, portfolio_impact_usd=impact, suspected_cause=cause, evidence=evidence or {})


class Tally:
    """Counts per (stage, class). Exact matches and tolerance matches are counted, never stored as rows; every other class keeps a full finding."""

    def __init__(self):
        self.counts = defaultdict(Counter)
        self.findings = []

    def add(self, stage, cls, f=None):
        self.counts[stage][cls] += 1
        if f is not None and cls not in ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE"):
            self.findings.append(f)

    def comparable(self, stage):
        return sum(v for k, v in self.counts[stage].items() if k not in NOT_COMPARABLE)

    def summary(self):
        return {s: dict(self.counts[s]) for s in STAGES if self.counts[s]}


# ---- Mode A: market-data parity ---------------------------------------------------------------------------------------------------------
def _candle_pair(ref, cand, tol, subject, delay_ms=None, protocol=None):
    """Returns (class, [differences]). Different venues or market types are never numerically compared: they are different markets."""
    if ref.get("venue") not in (None, "UNRECORDED") and cand.get("venue") not in (None, "UNRECORDED") and (ref["venue"], ref["market_type"]) != (cand["venue"], cand["market_type"]):
        return "SOURCE_MISMATCH", [dict(field="venue/market_type", expected=[ref["venue"], ref["market_type"]], observed=[cand["venue"], cand["market_type"]])]
    diffs, worst = [], "EXACT_MATCH"

    def note(cls, field, e, o):
        nonlocal worst
        diffs.append(dict(field=field, expected=e, observed=o))
        if SEVERITY[cls] > SEVERITY[worst]:
            worst = cls
    if ref["close_ms"] != cand["close_ms"]:
        note("TIMESTAMP_MISMATCH", "close_ms", ref["close_ms"], cand["close_ms"])
    if ref["n"] != cand["n"]:
        note("MARKET_DATA_MISMATCH", "trade_count", ref["n"], cand["n"])
    for f in ("o", "h", "l", "c"):
        if abs(ref[f] - cand[f]) > tol[{"o": "open", "h": "high", "l": "low", "c": "close"}[f]]:
            note("MARKET_DATA_MISMATCH", f, ref[f], cand[f])
    dv = abs(ref["v"] - cand["v"])
    if dv > 0:
        if dv <= tol["volume"] * max(1.0, abs(ref["v"])):
            if worst == "EXACT_MATCH":
                worst = "WITHIN_DECLARED_TOLERANCE"
            diffs.append(dict(field="v", expected=ref["v"], observed=cand["v"], within_tolerance=True))
        else:
            note("MARKET_DATA_MISMATCH", "v", ref["v"], cand["v"])
    if ref.get("revision", 0) != cand.get("revision", 0) and worst not in ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE", "SOURCE_MISMATCH", "TIMESTAMP_MISMATCH"):
        # the source itself published a different version of this candle: that explains the value difference, it is not a wrong value
        diffs.append(dict(field="revision", expected=ref.get("revision", 0), observed=cand.get("revision", 0)))
        worst = "REVISION_DIFFERENCE"
    if worst in ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE") and delay_ms is not None and ref.get("first_seen_ms") and cand.get("first_seen_ms"):
        avail = C.close_ms(cand["interval"], cand["open_ms"]) + 1 + delay_ms
        if cand["first_seen_ms"] - avail > delay_ms * 4 and ref["first_seen_ms"] - avail <= delay_ms * 4:
            worst = "OBSERVATION_DELAY"
            diffs.append(dict(field="first_seen_ms", expected=ref["first_seen_ms"], observed=cand["first_seen_ms"]))
    return worst, diffs


def market_data_parity(reference, candidate, assets, intervals, protocol, start_ms=None, end_ms=None, funding=None, marks=None, source_ids=("live", "historical")):
    """`reference` and `candidate` are CandleSource-like objects. Optional `funding=(ref_feed, cand_feed)` and `marks=(ref_feed, cand_feed)` add funding-rate and mark parity.
    Returns (tally, notes). Candles present on only one side are INSUFFICIENT_EVIDENCE, never a mismatch and never a match."""
    tol = protocol["parity"]["market_data_tolerances"]
    delay = protocol["availability"]["candle_available_delay_ms"]
    t = Tally()
    for a in assets:
        for iv in intervals:
            ref = {r["open_ms"]: r for r in reference.rows(a, iv, start_ms, end_ms)}
            cand = {r["open_ms"]: r for r in candidate.rows(a, iv, start_ms, end_ms)}
            for k in sorted(set(ref) | set(cand)):
                subject = f"{a}:{iv}:{k}"
                if k not in ref or k not in cand:
                    t.add("market_data", "INSUFFICIENT_EVIDENCE", finding("market_data", "INSUFFICIENT_EVIDENCE", subject, refs=[source_ids[0] if k in ref else source_ids[1]],
                                                                          cause="observation exists on one side only", evidence=dict(side="reference_only" if k in ref else "candidate_only")))
                    continue
                cls, diffs = _candle_pair(ref[k], cand[k], tol, subject, delay, protocol)
                f = None
                if cls not in ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE"):
                    d0 = diffs[0]
                    f = finding("market_data", cls, subject, d0.get("expected"), d0.get("observed"), list(source_ids), "market_data", cause="candle field disagreement" if cls == "MARKET_DATA_MISMATCH" else cls.lower(),
                                evidence=dict(differences=diffs))
                t.add("market_data", cls, f)
    if funding:
        fr, fc = funding
        for a in assets:
            ref = {r["hour"]: r for r in fr.rates(a, start_ms, end_ms)}
            cand = {r["hour"]: r for r in fc.rates(a, start_ms, end_ms)}
            for h in sorted(set(ref) | set(cand)):
                subject = f"{a}:funding:{h}"
                if h not in ref or h not in cand:
                    t.add("market_data", "INSUFFICIENT_EVIDENCE", finding("market_data", "INSUFFICIENT_EVIDENCE", subject, cause="funding hour on one side only"))
                elif abs(ref[h]["rate"] - cand[h]["rate"]) > tol["funding_rate"]:
                    t.add("market_data", "MARKET_DATA_MISMATCH", finding("market_data", "MARKET_DATA_MISMATCH", subject, ref[h]["rate"], cand[h]["rate"], list(source_ids), "market_data", cause="funding rate disagreement"))
                else:
                    t.add("market_data", "EXACT_MATCH")
    if marks:
        mr, mc = marks
        for a in assets:
            ref = {r["t"]: r for r in mr.marks(a, start_ms, end_ms)}
            cand = {r["t"]: r for r in mc.marks(a, start_ms, end_ms)}
            for ts in sorted(set(ref) & set(cand)):
                rel = _rel(ref[ts]["mark"], cand[ts]["mark"])
                if rel is None or rel > tol["mark_price_relative"]:
                    t.add("market_data", "MARKET_DATA_MISMATCH", finding("market_data", "MARKET_DATA_MISMATCH", f"{a}:mark:{ts}", ref[ts]["mark"], cand[ts]["mark"], list(source_ids), "market_data", cause="mark price disagreement"))
                else:
                    t.add("market_data", "EXACT_MATCH" if rel == 0 else "WITHIN_DECLARED_TOLERANCE")
    return t


# ---- Mode B: recorded-input decision parity ---------------------------------------------------------------------------------------------
def _values_equal(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return a == b or (math.isnan(a) and math.isnan(b))
        except TypeError:
            return False
    return a == b


def deep_diff(a, b, path=""):
    """First differing leaf as (path, a, b) or None. Floats compare exactly: a deterministic replay on identical inputs reproduces every bit."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return (f"{path}/{k}", a.get(k, "<absent>"), b.get(k, "<absent>"))
            d = deep_diff(a[k], b[k], f"{path}/{k}")
            if d:
                return d
        return None
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return (f"{path}/len", len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            d = deep_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if _values_equal(a, b) else (path, a, b)


class RecordedCase:
    """One live decision with everything needed to re-run it.

    inputs         the exact inputs JEV had (None when they were not retained)
    recorded       what JEV recorded: dict with `forecast` {member: p}, `stages` [ {stage, status, data} ... in pipeline order ], `decision` {action, no_trade_reason, side},
                   `leverage`, `margin_usd`, `execution` {entry_px, exit_px, net_pnl_usd...}, `portfolio` {equity...}
    versions       {code, protocol_sha, params_digest, model_version} the live run used
    """

    def __init__(self, case_id, asset, decision_id, inputs, recorded, versions, original_pnl_usd=None):
        self.case_id, self.asset, self.decision_id, self.inputs, self.recorded, self.versions, self.original_pnl_usd = case_id, asset, decision_id, inputs, recorded, versions, original_pnl_usd


def verifiable(case, replay_versions):
    """None when the case can be compared, else (classification, reason). Current weights or a different code version are never silently substituted."""
    if case.inputs is None:
        return "UNVERIFIABLE", "the original inputs were not retained"
    missing = [k for k in ("code", "protocol_sha", "params_digest", "model_version") if not case.versions.get(k)]
    if missing:
        return "UNVERIFIABLE", "original version information missing: " + ", ".join(missing)
    for k in ("code", "protocol_sha", "params_digest", "model_version"):
        if case.versions[k] != replay_versions.get(k):
            return "MODEL_VERSION_MISMATCH", f"{k} differs (live {case.versions[k]!r}, replay {replay_versions.get(k)!r}); a comparison would not test the replay"
    if case.recorded.get("initial_state_complete") is False:
        return "INITIAL_STATE_MISMATCH", "the portfolio state at decision time is not reproducible"
    return None


def record_parity(case, replayed, stage_order):
    """Compare a replay against the recording stage by stage. Returns [finding]. A single clean list means every stage agreed."""
    out = []
    rec, rep = case.recorded, replayed
    first = None

    def add(stage, cls, subject, e, o, model=None, cause=None, evidence=None, diverge=None):
        nonlocal first
        first = first or diverge or stage
        out.append(finding(stage, cls, subject, e, o, [case.case_id], diverge or first, model, case.decision_id, None, cause, evidence))
    # forecasts, member by member
    for m in sorted(set(rec.get("forecast", {})) | set(rep.get("forecast", {}))):
        e, o = rec.get("forecast", {}).get(m), rep.get("forecast", {}).get(m)
        if not _values_equal(e, o):
            add("forecast", "PREDICTION_MISMATCH", f"{case.decision_id}:forecast:{m}", e, o, m, "member forecast differs on identical inputs", diverge=f"forecast:{m}")
    # decision pipeline, in order
    rs = {s["stage"]: s for s in rec.get("stages", [])}
    ps = {s["stage"]: s for s in rep.get("stages", [])}
    for name in stage_order:
        if name in rs or name in ps:
            d = deep_diff(rs.get(name), ps.get(name), name)
            if d:
                add("decision", "FEATURE_MISMATCH" if name in ("MARKET_INPUTS", "FORECASTS") else "DECISION_MISMATCH", f"{case.decision_id}:{name}", d[1], d[2], None,
                    "pipeline stage differs on identical inputs", dict(path=d[0]), diverge=name)
                break
    rd, pd = rec.get("decision", {}), rep.get("decision", {})
    if rd.get("action") != pd.get("action"):
        add("decision", "DECISION_MISMATCH", f"{case.decision_id}:action", rd.get("action"), pd.get("action"), cause="trade / no-trade decision differs")
    elif rd.get("no_trade_reason") != pd.get("no_trade_reason"):
        add("decision", "REJECTION_REASON_MISMATCH", f"{case.decision_id}:reason", rd.get("no_trade_reason"), pd.get("no_trade_reason"), cause="same decision, different stated reason")
    for key, stage, cls in (("leverage", "leverage", "LEVERAGE_MISMATCH"), ("margin_usd", "leverage", "LEVERAGE_MISMATCH")):
        if not _values_equal(rec.get(key), rep.get(key)):
            add(stage, cls, f"{case.decision_id}:{key}", rec.get(key), rep.get(key), cause=f"{key} differs")
    if rec.get("execution") is not None or rep.get("execution") is not None:
        d = deep_diff(rec.get("execution"), rep.get("execution"), "execution")
        if d:
            add("execution", "EXECUTION_MISMATCH", f"{case.decision_id}:execution", d[1], d[2], cause="simulated execution differs", evidence=dict(path=d[0]))
    if rec.get("portfolio") is not None or rep.get("portfolio") is not None:
        d = deep_diff(rec.get("portfolio"), rep.get("portfolio"), "portfolio")
        if d:
            add("portfolio", "PORTFOLIO_MISMATCH", f"{case.decision_id}:portfolio", d[1], d[2], cause="portfolio state differs", evidence=dict(path=d[0]))
    return out


def recorded_input_parity(cases, replay_fn, replay_versions, stage_order, protocol=None):
    """`replay_fn(inputs)` re-runs the decision procedure and returns the same shape as RecordedCase.recorded. Returns a Tally."""
    t = Tally()
    for case in cases:
        v = verifiable(case, replay_versions)
        if v:
            cls, why = v
            t.add("decision", cls, finding("decision", cls, f"{case.decision_id}", None, None, [case.case_id], None, None, case.decision_id, None, why, dict(versions=case.versions)))
            continue
        fs = record_parity(case, replay_fn(case.inputs), stage_order)
        for stage in ("forecast", "decision", "leverage", "execution", "portfolio"):
            stage_fs = [f for f in fs if f["stage"] == stage]
            applicable = stage in ("forecast", "decision") or stage in case.recorded or (stage == "leverage" and "leverage" in case.recorded)
            if stage_fs:
                for f in stage_fs:
                    t.add(stage, f["classification"], f)
            elif applicable and (stage != "execution" or case.recorded.get("execution") is not None) and (stage != "portfolio" or case.recorded.get("portfolio") is not None):
                t.add(stage, "EXACT_MATCH")
    return t


# ---- Mode C: three-way source-replay fidelity -------------------------------------------------------------------------------------------
def source_replay_fidelity(cases, recorded_input_fn, source_fn, replay_versions, stage_order):
    """recorded_input_fn(inputs): replay on the exact recorded inputs. source_fn(case): replay from independently obtained historical sources (returns None when the sources cannot
    reconstruct the inputs). Attribution: original != recorded-input replay -> REPLAY_IMPLEMENTATION_DEFECT; recorded-input replay != source replay -> HISTORICAL_DATA_LIMITATION."""
    t = Tally()
    attribution = Counter()
    for case in cases:
        v = verifiable(case, replay_versions)
        if v:
            t.add("decision", v[0], finding("decision", v[0], case.decision_id, cause=v[1]))
            attribution["NOT_VERIFIABLE"] += 1
            continue
        rir = recorded_input_fn(case.inputs)
        defect = record_parity(case, rir, stage_order)
        if defect:
            attribution["REPLAY_IMPLEMENTATION_DEFECT"] += 1
            for f in defect:
                f["suspected_cause"] = "REPLAY_IMPLEMENTATION_DEFECT: replay disagrees with the recording on the recording's own inputs"
                t.add(f["stage"], f["classification"], f)
            continue
        src = source_fn(case)
        if src is None:
            attribution["SOURCES_CANNOT_RECONSTRUCT_INPUTS"] += 1
            t.add("decision", "INSUFFICIENT_EVIDENCE", finding("decision", "INSUFFICIENT_EVIDENCE", case.decision_id, cause="the historical sources cannot reconstruct this case's inputs"))
            continue
        limit = record_parity(RecordedCase(case.case_id, case.asset, case.decision_id, case.inputs, rir, case.versions), src, stage_order)
        if limit:
            attribution["HISTORICAL_DATA_LIMITATION"] += 1
            for f in limit:
                f["suspected_cause"] = "HISTORICAL_DATA_LIMITATION: the replay is faithful but the independently obtained inputs differ"
                t.add(f["stage"], f["classification"], f)
        else:
            attribution["EXACT"] += 1
            for stage in ("forecast", "decision"):
                t.add(stage, "EXACT_MATCH")
    return t, dict(attribution)


# ---- gates ------------------------------------------------------------------------------------------------------------------------------
def gates(tally, protocol):
    """One verdict per research capability from the frozen protocol. ELIGIBLE needs enough comparable observations at every required stage and no critical mismatch there;
    a critical mismatch QUARANTINES every capability that requires that stage."""
    pr = protocol["parity"]
    need, critical = pr["min_comparisons_for_eligibility"], set(pr["critical_classes"])
    crit_stage = {s: sum(v for k, v in tally.counts[s].items() if k in critical) for s in STAGES}
    out = {}
    for name, spec in pr["gates"].items():
        reasons, quarantined = [], False
        for s in spec["requires"]:
            comp, c = tally.comparable(s), crit_stage[s]
            if c:
                reasons.append(f"{s}: {c} critical mismatch(es)")
                quarantined = quarantined or pr["critical_quarantines"]
            if comp < need:
                reasons.append(f"{s}: {comp} comparable observation(s), {need} required")
        status = "QUARANTINED" if quarantined else ("ELIGIBLE" if not reasons else "NOT_ELIGIBLE")
        out[name] = dict(status=status, reasons=reasons, comparable={s: tally.comparable(s) for s in spec["requires"]}, quarantined=quarantined)
    return out


# ---- recording --------------------------------------------------------------------------------------------------------------------------
MODES = {"A": "A_MARKET_DATA", "B": "B_RECORDED_INPUT", "C": "C_SOURCE_REPLAY"}


def record_run(db, mode, tally, protocol_sha, protocol, now, as_of_ms, code_commit=None, extra=None):
    from . import db as DB
    g = gates(tally, protocol)
    summary = dict(stages=tally.summary(), gates={k: v["status"] for k, v in g.items()}, critical=sum(v for s in STAGES for k, v in tally.counts[s].items() if k in set(protocol["parity"]["critical_classes"])),
                   not_comparable=sum(v for s in STAGES for k, v in tally.counts[s].items() if k in NOT_COMPARABLE), protocol_sha=protocol_sha,
                   note="there is no aggregate parity score by design; read the per-stage counts and the gates", extra=extra or {})
    run_id = "PR-" + C.digest([mode, as_of_ms, summary, [f["subject"] for f in tally.findings]])[:20]
    with DB.tx(db):
        if db.execute("SELECT 1 FROM rp_parity_runs WHERE parity_run_id=?", (run_id,)).fetchone():
            return run_id, g
        db.execute("INSERT INTO rp_parity_runs VALUES(?,?,?,?,?,?,?)", (run_id, MODES[mode], int(as_of_ms), int(now), protocol_sha, code_commit, C.dump(summary)))
        for i, f in enumerate(tally.findings):
            fid = f"F-{i:06d}-" + C.digest([f["subject"], f["classification"]])[:8]
            db.execute("INSERT INTO rp_parity_findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run_id, fid, f["stage"], f["classification"], f["subject"], C.dump(f["expected"]), C.dump(f["observed"]),
                       f["abs_diff"], f["rel_diff"], C.dump(f["source_refs"]), f["earliest_divergent_stage"], f["affected_model"], f["affected_decision"], f["portfolio_impact_usd"], f["suspected_cause"], C.dump(f["evidence"])))
        for name, v in g.items():
            db.execute("INSERT INTO rp_parity_gates VALUES(?,?,?,?,?,?)", (run_id, name, v["status"], C.dump(v["reasons"]), min(v["comparable"].values()) if v["comparable"] else 0, int(v["quarantined"])))
    return run_id, g


def recurring_patterns(db, min_count=3):
    """The same (stage, class, suspected cause) appearing repeatedly across runs is a systematic fault, not noise."""
    rows = db.execute("""SELECT stage,classification,suspected_cause,count(*) n,count(DISTINCT parity_run_id) runs FROM rp_parity_findings
                         WHERE classification NOT IN ('INSUFFICIENT_EVIDENCE','UNVERIFIABLE') GROUP BY stage,classification,suspected_cause HAVING count(*)>=? ORDER BY n DESC""", (min_count,)).fetchall()
    return [dict(r) for r in rows]


def degradation(db, mode):
    """Compares the latest run of a mode with the previous one: more critical findings, or a gate that lost eligibility, after a software change."""
    runs = db.execute("SELECT parity_run_id,summary,code_commit FROM rp_parity_runs WHERE mode=? ORDER BY as_of_ms DESC,created_ms DESC LIMIT 2", (MODES[mode],)).fetchall()
    if len(runs) < 2:
        return dict(status="NO_BASELINE")
    import json
    new, old = json.loads(runs[0]["summary"]), json.loads(runs[1]["summary"])
    lost = [g for g, s in new["gates"].items() if old["gates"].get(g) == "ELIGIBLE" and s != "ELIGIBLE"]
    return dict(status="DEGRADED" if new["critical"] > old["critical"] or lost else "STABLE", critical_before=old["critical"], critical_after=new["critical"], gates_lost=lost,
                code_before=runs[1]["code_commit"], code_after=runs[0]["code_commit"], code_changed=runs[0]["code_commit"] != runs[1]["code_commit"])
