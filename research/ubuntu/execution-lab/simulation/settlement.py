"""Position-specific settlement: the canonical way to answer "what would THIS position (leverage, margin, entry time, exit rule) have earned?".

Reuse, not re-implementation: funding and liquidation for every position slice come from Central's own `margin.evaluate`, exit/entry prices from
Central's own validated quotes (plus observed depth), fees and slippage from Central's own constants. This module only orchestrates them for positions
Central did not take, and refuses to answer when the observed path cannot support an answer.

Causality: an exit rule is shown marks up to time T only; the exit executes at a later quote observed after T. Nothing is ever filled at a trigger
price, at a historical extreme, or at a price observed before the decision."""
from dataclasses import dataclass, field

from . import evidence as EV
from .market import GAP_MS
from .position import PositionBook
from .rules import Ctx, Exit, Reduce, liquidation_ratio

SETTLED, LIQUIDATED, OPEN, NOT_FILLED, UNRESOLVED_STATUS = "SETTLED", "LIQUIDATED", "OPEN", "NOT_FILLED", "UNRESOLVED"
SOFTWARE = "simulation-1.0"


@dataclass
class SimResult:
    simulation_id: str
    status: str
    evidence: str
    approximate: bool
    net_pnl_usd: float = None
    gross_pnl_usd: float = None
    fees_usd: float = None
    funding_usd: float = None
    slippage_usd: float = None
    entry_px: float = None
    exit_px: float = None
    qty: float = None
    margin_usd: float = None
    leverage: int = None
    notional_usd: float = None
    mfe_usd: float = None
    mae_usd: float = None
    entry_ms: int = None
    exit_ms: int = None
    exit_reason: str = None
    liquidated: bool = False
    bounds: dict = None
    flags: list = field(default_factory=list)
    timeline: list = field(default_factory=list)
    unrealized_gross_usd: float = None
    software: str = SOFTWARE

    def to_dict(self):
        return dict(self.__dict__)


def _unresolved(spec, flags, timeline, why):
    flags = list(flags) + [why]
    return SimResult(spec.simulation_id, UNRESOLVED_STATUS, EV.UNRESOLVED, True, margin_usd=spec.margin_usd, leverage=spec.leverage,
                     notional_usd=spec.notional_usd, flags=flags, timeline=timeline, bounds=dict(lower_usd=-spec.margin_usd, upper_usd=None))


def simulate(spec, market, tranches, rule, horizon_ms, now_ms, provenance="HISTORICAL_RECONSTRUCTION", latency_ms=5_000, retry_ms=120_000, min_fill=0.5):
    """Simulate one position through its exit. `tranches` = [dict(t_ms, fraction)] resolved causally by the entry policy; `rule` = a fresh exit rule;
    `horizon_ms` = the original forecast deadline (a position is closed there if no rule exited it earlier); `now_ms` = the latest time that may be observed."""
    mech = market.mech
    margin_mod, fee, a, side, lev = mech["margin"], spec.fee, spec.asset, spec.side, spec.leverage
    book = PositionBook(spec, fee)
    timeline = [dict(t=spec.decision_ms, event="DECISION", policy=spec.policy_id)]
    flags = []

    # ---- 1. entry fills ---------------------------------------------------------------
    parts = []                                   # one dict per fill: e (Central entry dict), qty, margin
    pending_entries = False
    slip_usd = 0.0
    no_data = liquidity_refused = 0
    for tr in sorted(tranches, key=lambda x: x["t_ms"]):
        t = int(tr["t_ms"])
        if t > now_ms:
            pending_entries = True
            break
        q = market.quote(a, t)
        if not q or q["source"] < spec.decision_ms:
            timeline.append(dict(t=t, event="ENTRY_NOT_FILLED", why="no valid quote observed after the decision"))
            no_data += 1
            continue
        px_est = q["ask"] if side == 1 else q["bid"]
        target = spec.margin_usd * tr["fraction"] * lev / px_est
        f = market.execute(a, t, side, target, spec.decision_ms, min_fill)
        if not f:
            timeline.append(dict(t=t, event="ENTRY_NOT_FILLED", why="insufficient observed liquidity"))
            liquidity_refused += 1
            continue
        if f["basis"] != "BOOK_DEPTH":
            flags.append("ENTRY_TOP_OF_BOOK_ONLY")
        if f["partial"]:
            flags.append("PARTIAL_ENTRY_FILL")
        book.fill(f["qty"], f["px"], t)
        m = f["qty"] * f["px"] / lev
        parts.append(dict(e=dict(at=t, px=f["px"], margin=m), qty=f["qty"], open=f["qty"]))
        slip_usd += f["qty"] * abs(f["px"] - f["mid"])
        timeline.append(dict(t=t, event="ENTRY_FILL", qty=f["qty"], px=f["px"], basis=f["basis"]))
    if not parts:
        if pending_entries:
            return SimResult(spec.simulation_id, OPEN, EV.INCOMPLETE_EVIDENCE, True, margin_usd=spec.margin_usd, leverage=spec.leverage,
                             notional_usd=spec.notional_usd, flags=["ENTRY_PENDING"], timeline=timeline)
        if no_data and not liquidity_refused:      # nothing was observable: that is missing evidence, not a known absence of exposure
            return _unresolved(spec, flags, timeline, "ENTRY_QUOTE_UNAVAILABLE")
        return SimResult(spec.simulation_id, NOT_FILLED, EV.PROSPECTIVE_SHADOW_EXECUTION if provenance == "PROSPECTIVE" else EV.POSITION_SPECIFIC_SIMULATION,
                         False, net_pnl_usd=0.0, gross_pnl_usd=0.0, fees_usd=0.0, funding_usd=0.0, slippage_usd=0.0, qty=0.0, margin_usd=spec.margin_usd,
                         leverage=lev, notional_usd=spec.notional_usd, flags=flags + ["NO_EXPOSURE"], timeline=timeline)
    first_fill = parts[0]["e"]["at"]
    if len(parts) > 1:
        flags.append("TRANCHE_ISOLATED_MARGIN")      # each stage is liquidation-tested as its own isolated slice; a documented approximation

    # ---- 2. monitor the observable path; the rule sees marks <= now only ---------------
    marks = market.marks(a, first_fill, min(horizon_ms, now_ms))
    exits = []                                   # (trigger_ms, fraction_of_open, reason, ambiguous)
    mfe = mae = 0.0
    prev_t = first_fill
    max_gap = 0
    last_mark = None
    prev_mark = None
    open_frac = 1.0
    stop = False
    for t, mark, maximum in marks:
        gap = t - prev_t
        max_gap = max(max_gap, gap)
        prev_t = t
        last_mark = (t, mark, maximum)
        filled = [p for p in parts if p["e"]["at"] <= t]
        if not filled:
            continue
        qf = sum(p["qty"] for p in filled)
        avg = sum(p["qty"] * p["e"]["px"] for p in filled) / qf
        pnl_pct = side * (mark / avg - 1.0)
        mfe, mae = max(mfe, pnl_pct), min(mae, pnl_pct)
        if open_frac <= 1e-9:
            break
        liq_px = avg * liquidation_ratio(side, lev, fee, maximum)
        ctx = Ctx(now=t, mark=mark, side=side, avg_entry=avg, leverage=lev, open_frac=open_frac, elapsed_ms=t - first_fill, remaining_ms=horizon_ms - t,
                  pnl_pct=pnl_pct, mfe_pct=mfe, mae_pct=mae, liq_distance_pct=side * (mark - liq_px) / mark, notional_usd=qf * avg,
                  risk_budget_usd=spec.risk_budget_usd, gap_ms=gap, prev_mark=prev_mark, extras=spec.config.get("extras", {}))
        d = rule.decide(ctx)
        prev_mark = mark
        if isinstance(d, Exit):
            exits.append((t, 1.0, d.reason, d.ambiguous or gap > GAP_MS))
            open_frac = 0.0
            stop = True
            break
        if isinstance(d, Reduce) and 0 < d.fraction < 1:
            exits.append((t, d.fraction, d.reason, gap > GAP_MS))
            open_frac *= (1 - d.fraction)
    if not stop and open_frac > 1e-9:
        if horizon_ms <= now_ms:
            exits.append((horizon_ms, 1.0, "forecast horizon", False))
        else:
            # still open: mark-to-market only, never counted as a result
            unreal = None
            if last_mark:
                qf = sum(p["qty"] for p in parts)
                avg = sum(p["qty"] * p["e"]["px"] for p in parts) / qf
                unreal = round(qf * side * (last_mark[1] - avg) * 1.0, 8)
            return SimResult(spec.simulation_id, OPEN, EV.INCOMPLETE_EVIDENCE, True, margin_usd=spec.margin_usd, leverage=lev, notional_usd=spec.notional_usd,
                             entry_px=book.avg_entry(), qty=book.filled_qty(), entry_ms=first_fill, flags=flags + ["STILL_OPEN"], timeline=timeline,
                             unrealized_gross_usd=unreal, mfe_usd=round(mfe * book.filled_qty() * book.avg_entry(), 8), mae_usd=round(mae * book.filled_qty() * book.avg_entry(), 8))

    # ---- 3. execute and settle every exit slice through Central's mechanics -----------
    ambiguous = False
    liquidated_at = None
    unresolved_why = None
    net = gross = funding = fees = 0.0
    last_exit = None
    for trigger, frac, reason, amb in exits:
        ambiguous = ambiguous or amb
        qty_goal = sum(p["open"] for p in parts) * frac
        remaining = qty_goal
        n = trigger + latency_ms
        deadline = trigger + latency_ms + retry_ms
        timeline.append(dict(t=trigger, event="EXIT_TRIGGER", reason=reason, ambiguous=amb))
        while remaining > 1e-12 and n <= min(now_ms, deadline):
            f = market.execute(a, n, -side, remaining, trigger, min_fraction=0.25)
            if not f:
                n += 30_000
                continue
            if f["basis"] != "BOOK_DEPTH":
                flags.append("EXIT_TOP_OF_BOOK_ONLY")
            qty_slice = f["qty"]
            tot_open = sum(p["open"] for p in parts)
            slice_net = 0.0
            for p in parts:
                if p["open"] <= 1e-12:
                    continue
                share = qty_slice * p["open"] / tot_open
                m_share = p["e"]["margin"] * share / p["qty"]
                e = dict(p["e"], margin=m_share)
                risk = margin_mod.evaluate(market.feed, market.books, a, e, side, share, n, fee)
                if risk.get("coverage_gap"):
                    flags.append("PATH_COVERAGE_GAP")
                if "pnl" in risk:                        # Central's own liquidation: the position cannot recover or earn anything afterwards
                    liquidated_at = risk.get("at", n)
                    liq_pnl = risk["pnl"]
                    if len(parts) > 1:
                        flags.append("MULTI_TRANCHE_LIQUIDATION_BOUNDED")
                        liq_pnl = -sum(q["e"]["margin"] * q["open"] / q["qty"] for q in parts if q["open"] > 1e-12)   # conservative: every open slice is lost
                    net += slice_net + liq_pnl
                    book.add_funding(risk.get("funding_usd", 0.0))
                    book.liquidate(liquidated_at, risk.get("px"))
                    timeline.append(dict(t=liquidated_at, event="LIQUIDATED", reason=risk.get("reason"), pnl=liq_pnl))
                    break
                if risk["blocked"]:
                    unresolved_why = "SETTLEMENT_" + str(risk["blocked"]).upper().replace(" ", "_")
                    break
                px = f["px"]
                part_net = max(-m_share, share * (side * (px - p["e"]["px"]) - fee * (px + p["e"]["px"])) + risk["funding_usd"])
                gross += share * side * (px - p["e"]["px"])
                fees += share * fee * (px + p["e"]["px"])
                funding += risk["funding_usd"]
                slice_net += part_net
                p["open"] -= share
                book.add_funding(risk["funding_usd"])
            if liquidated_at is not None or unresolved_why:
                break
            net += slice_net
            book.close(qty_slice, f["px"], n, reason)
            slip_usd += qty_slice * abs(f["px"] - f["mid"])
            last_exit = (n, f["px"], reason)
            timeline.append(dict(t=n, event="EXIT_FILL", qty=qty_slice, px=f["px"], reason=reason, basis=f["basis"]))
            remaining -= qty_slice
            n += 30_000
        if liquidated_at is not None or unresolved_why:
            break
        if remaining > 1e-9:
            unresolved_why = "EXIT_NOT_EXECUTABLE"      # no valid quote with enough depth after the trigger; never assume a fill
            break

    if unresolved_why:
        return _unresolved(spec, flags, timeline, unresolved_why)

    # ---- 4. path-quality and evidence classification ----------------------------------
    qty_total = book.filled_qty()
    avg0 = book.avg_entry()
    end_ms = liquidated_at if liquidated_at is not None else (last_exit[0] if last_exit else first_fill)
    max_gap = max(max_gap, 0)
    if max_gap > GAP_MS or "PATH_COVERAGE_GAP" in flags:
        flags.append("PATH_COVERAGE_GAP")
    path_gap = "PATH_COVERAGE_GAP" in flags
    bounded = ambiguous or "MULTI_TRANCHE_LIQUIDATION_BOUNDED" in flags
    approx = path_gap or bounded or any(f.startswith(("ENTRY_TOP", "EXIT_TOP", "PARTIAL")) for f in flags) or len(parts) > 1
    if path_gap:
        cls = EV.INCOMPLETE_EVIDENCE            # an unobserved interval might hide a liquidation; never assume survival
    elif bounded:
        cls = EV.CONSERVATIVE_BOUNDED_ESTIMATE
    elif provenance == "PROSPECTIVE":
        cls = EV.PROSPECTIVE_SHADOW_EXECUTION
    else:
        cls = EV.POSITION_SPECIFIC_SIMULATION
    bounds = None
    if path_gap or bounded:
        bounds = dict(lower_usd=round(-spec.margin_usd, 8), upper_usd=round(net, 8))
        if ambiguous:
            flags.append("AMBIGUOUS_STOP_TARGET_ORDER")
    if ambiguous and "AMBIGUOUS_STOP_TARGET_ORDER" not in flags:
        flags.append("AMBIGUOUS_STOP_TARGET_ORDER")
    status = LIQUIDATED if liquidated_at is not None else SETTLED
    book.check()
    return SimResult(
        spec.simulation_id, status, cls, approx, net_pnl_usd=round(net, 8), gross_pnl_usd=round(gross, 8), fees_usd=round(fees, 8), funding_usd=round(funding, 10),
        slippage_usd=round(slip_usd, 8), entry_px=avg0, exit_px=last_exit[1] if last_exit else None, qty=qty_total, margin_usd=spec.margin_usd, leverage=lev,
        notional_usd=spec.notional_usd, mfe_usd=round(mfe * qty_total * avg0, 8), mae_usd=round(mae * qty_total * avg0, 8), entry_ms=first_fill, exit_ms=end_ms,
        exit_reason=("liquidation" if liquidated_at is not None else (last_exit[2] if last_exit else None)), liquidated=liquidated_at is not None,
        bounds=bounds, flags=sorted(set(flags)), timeline=timeline)
