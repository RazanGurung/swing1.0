"""Economic prediction-error attribution, decision-quality classification and calibration mistake memory. Pure functions; the engine persists their results append-only.

Decision quality is judged with what was knowable at the decision cutoff; hindsight-optimal results are reported separately and never called a 'mistake' on their own. A losing trade can be a
justified decision (UNPROFITABLE_BUT_JUSTIFIED) and a winning one an unjustified decision (PROFITABLE_BUT_UNJUSTIFIED)."""
import math

CLASSES = ("CORRECT_ACCEPTANCE", "INCORRECT_ACCEPTANCE", "CORRECT_ABSTENTION", "INCORRECT_ABSTENTION", "PROFITABLE_BUT_UNJUSTIFIED", "UNPROFITABLE_BUT_JUSTIFIED", "INSUFFICIENT_EVIDENCE", "INFRASTRUCTURE_LIMITATION")
PATTERNS = ("SYSTEMATIC_EV_UNDERESTIMATION", "SYSTEMATIC_EV_OVERESTIMATION", "OVERCONFIDENT_PROBABILITY", "UNDERCONFIDENT_PROBABILITY", "EXCESSIVE_UNCERTAINTY_SHRINKAGE", "DOUBLE_COUNTED_UNCERTAINTY",
            "EXCESSIVE_EXECUTION_COST_ESTIMATE", "UNDERESTIMATED_EXECUTION_COST", "ASYMMETRIC_PAYOFF_IGNORED", "VOLATILITY_MODEL_ERROR", "INCORRECT_HOLDING_HORIZON", "EXCESSIVE_ABSTENTION", "INSUFFICIENT_ABSTENTION",
            "LEVERAGE_INEFFICIENCY", "MARGIN_INEFFICIENCY", "MISSING_INPUT_PENALTY", "REGIME_SPECIFIC_FAILURE", "SELECTION_BIAS", "INSUFFICIENT_MARKET_EVIDENCE")


def classify_decision(d):
    """`d`: dict(state, ev_unit_predicted, accepted, realized_net_usd or None, complete (execution-equivalent outcome), direction_correct, evidence_adequate).
    Rules use the decision-time expectation and the realised outcome together, and refuse to classify on incomplete evidence."""
    st = d.get("state")
    if st in ("INFRASTRUCTURE_LIMITATION", "MISSED_ELIGIBILITY_WINDOW", "NO_QUOTE", "EXECUTION_FAILURE"):
        return "INFRASTRUCTURE_LIMITATION"
    if d.get("realized_net_usd") is None or not d.get("complete") or not d.get("evidence_adequate", True):
        return "INSUFFICIENT_EVIDENCE"
    pnl, ev = d["realized_net_usd"], d.get("ev_unit_predicted")
    justified = ev is not None and ev > 0
    if d.get("accepted"):
        if pnl > 0:
            return "CORRECT_ACCEPTANCE" if justified else "PROFITABLE_BUT_UNJUSTIFIED"
        return "UNPROFITABLE_BUT_JUSTIFIED" if justified else "INCORRECT_ACCEPTANCE"
    # an abstention: the alternative's realised result under the predeclared executable action
    return "INCORRECT_ABSTENTION" if pnl > 0 and (ev is None or ev > 0 or d.get("alternative_was_executable")) else "CORRECT_ABSTENTION"


def error_record(pred, real):
    """Standardised, unit-explicit errors for one matured opportunity. Anything not observable stays None; nothing is imputed."""
    def diff(a, b):
        return None if a is None or b is None else b - a
    return dict(
        predicted_net_unit=pred.get("ev_unit"), realized_net_unit=real.get("net_unit"), ev_error=diff(pred.get("ev_unit"), real.get("net_unit")),
        probability_error=diff(pred.get("p_dir"), None if real.get("direction_correct") is None else float(real["direction_correct"])),
        win_magnitude_error=diff(pred.get("win_return"), real.get("win_return")), loss_magnitude_error=diff(pred.get("loss_return"), real.get("loss_return")),
        volatility_error=diff(pred.get("sigma_8h"), real.get("sigma_8h_realised")), funding_error=diff(pred.get("funding"), real.get("funding")), slippage_error=diff(pred.get("slippage"), real.get("slippage")),
        fee_error=diff(pred.get("fees"), real.get("fees")), cost_error=diff(pred.get("cost"), real.get("cost")), fill_error=diff(pred.get("p_fill"), real.get("fill_ratio")),
        holding_error=diff(pred.get("holding_bars"), real.get("holding_bars")), directional_error=(None if real.get("direction_correct") is None else (0 if real["direction_correct"] else 1)))


def _t(xs):
    n = len(xs)
    if n < 2:
        return None, None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return m, (m / (sd / math.sqrt(n)) if sd > 0 else (math.inf if m else 0.0))


def detect_patterns(records, protocol=None, calibration=None, payoff=None, bias_verdict=None, rejected=None):
    """Recurring patterns over INDEPENDENT records (one per opportunity). A pattern needs `min_n` observations and a consistent sign (|t| >= 2). Returns a list of dicts with their evidence; thin or
    inconsistent data yields no pattern, never a guess."""
    min_n = (protocol or {}).get("min_independent_for_estimate", 12)
    out = []

    def add(name, n, stat, detail, impact=None):
        out.append(dict(pattern=name, independent=n, statistic=stat, detail=detail, impact=impact))
    ev = [r["ev_error"] for r in records if r.get("ev_error") is not None]
    m, t = _t(ev)
    if len(ev) >= min_n and t is not None and abs(t) >= 2:
        add("SYSTEMATIC_EV_UNDERESTIMATION" if m > 0 else "SYSTEMATIC_EV_OVERESTIMATION", len(ev), dict(mean_error=m, t=t), "realised net return per unit notional differs from the prediction in one direction")
    ce = [r["cost_error"] for r in records if r.get("cost_error") is not None]
    m, t = _t(ce)
    if len(ce) >= min_n and t is not None and abs(t) >= 2:
        add("UNDERESTIMATED_EXECUTION_COST" if m > 0 else "EXCESSIVE_EXECUTION_COST_ESTIMATE", len(ce), dict(mean_error=m, t=t), "realised explicit cost differs from the estimate in one direction")
    ve = [r["volatility_error"] for r in records if r.get("volatility_error") is not None]
    m, t = _t(ve)
    if len(ve) >= min_n and t is not None and abs(t) >= 2:
        add("VOLATILITY_MODEL_ERROR", len(ve), dict(mean_error=m, t=t), "realised 8h volatility differs from the estimate in one direction")
    he = [r["holding_error"] for r in records if r.get("holding_error") is not None]
    m, t = _t(he)
    if len(he) >= min_n and t is not None and abs(t) >= 2:
        add("INCORRECT_HOLDING_HORIZON", len(he), dict(mean_error=m, t=t), "realised holding duration differs from the plan in one direction")
    if calibration and calibration.get("n", 0) >= min_n and calibration.get("slope") is not None:
        s = calibration["slope"]
        if s < 0.8:
            add("OVERCONFIDENT_PROBABILITY", calibration["n"], dict(slope=s, intercept=calibration.get("intercept")), "stated probabilities are further from 50% than outcomes justify")
        elif s > 1.25:
            add("UNDERCONFIDENT_PROBABILITY", calibration["n"], dict(slope=s, intercept=calibration.get("intercept")), "stated probabilities are closer to 50% than outcomes justify")
    if payoff and payoff.get("status") == "ESTIMATED" and payoff["n"] >= min_n:
        w, l = payoff["win_scale"], payoff["loss_scale"]
        if abs(w / l - 1) > 0.20:
            add("ASYMMETRIC_PAYOFF_IGNORED", payoff["n"], dict(win_scale=w, loss_scale=l, ratio=w / l), "winning and losing magnitudes differ, but the incumbent assumes they are equal")
    if rejected:
        shrunk = [r for r in rejected if r.get("edge_removed_by_shrinkage") is not None]
        mis = [r for r in rejected if r.get("fallback_penalty") and r.get("realized_net_unit") is not None]
        if len(shrunk) >= min_n:
            share = sum(1 for r in shrunk if r["edge_removed_by_shrinkage"] > 0.5 and (r.get("realized_net_unit") or 0) > 0) / len(shrunk)
            if share > 0.5:
                add("EXCESSIVE_UNCERTAINTY_SHRINKAGE", len(shrunk), dict(share=share), "most rejected-but-profitable opportunities lost over half their edge to shrinkage")
        if len(mis) >= min_n and sum(1 for r in mis if r["realized_net_unit"] > 0) / len(mis) > 0.5:
            add("MISSING_INPUT_PENALTY", len(mis), dict(share=sum(1 for r in mis if r["realized_net_unit"] > 0) / len(mis)), "opportunities penalised for a missing input were mostly profitable")
        dbl = [r for r in rejected if r.get("double_counted_uncertainty")]
        if len(dbl) >= min_n:
            add("DOUBLE_COUNTED_UNCERTAINTY", len(dbl), dict(count=len(dbl)), "the same missing input appears in both the fallback uncertainty and a prior-weight fallback")
    if bias_verdict == "INCONCLUSIVE_DUE_TO_MISSING_EVIDENCE":
        add("SELECTION_BIAS", len(records), dict(verdict=bias_verdict), "settled outcomes are not representative of all matured opportunities")
    return out


class MistakeMemory:
    """In-memory view of the append-only pattern history; the engine persists every change. A correction attempt is recorded with its result so the same ineffective change is never proposed again."""

    def __init__(self, rows=None):
        self.patterns = {}
        for r in rows or []:
            self.patterns[r["pattern"]] = r

    def observe(self, pat, at_ms):
        cur = self.patterns.get(pat["pattern"])
        if cur is None:
            self.patterns[pat["pattern"]] = dict(pattern=pat["pattern"], first_ms=at_ms, latest_ms=at_ms, independent=pat["independent"], statistic=pat["statistic"], attempts=[], resolved=False)
        else:
            cur.update(latest_ms=at_ms, independent=max(cur["independent"], pat["independent"]), statistic=pat["statistic"])
        return self.patterns[pat["pattern"]]

    def record_attempt(self, pattern, family, changes, result):
        self.patterns[pattern]["attempts"].append(dict(family=family, changes=changes, result=result))

    def tried(self, pattern, changes):
        return any(a["changes"] == changes and a["result"] in ("INEFFECTIVE", "REJECTED", "FAILED") for a in self.patterns.get(pattern, {}).get("attempts", []))

    def attempts(self, pattern, family):
        return sum(1 for a in self.patterns.get(pattern, {}).get("attempts", []) if a["family"] == family)
