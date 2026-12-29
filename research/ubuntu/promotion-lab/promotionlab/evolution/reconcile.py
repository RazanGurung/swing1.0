"""Reproducible reconciliation: what the engine discovers from the primary study rows, set beside an independent audit of the same trades. A check passes when the two agree; a quantity only the audit
can supply is reported as such and is never fed back into the diagnosis."""
import datetime as dt
import statistics

from . import episodes as EP, findings as FD

SLOT_SECONDS = 14400
TOL = 0.005


def utc_day(day_index):
    return (dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(days=day_index)).strftime("%Y-%m-%d")


def discover(opps, asset="ETH", fixture=None):
    """Everything the engine finds without being told what to look for. `fixture` (an AuditCsv) only adds the fields the primary rows lack."""
    ts = [t for t in FD.trades_of(opps) if t["asset"] == asset]
    wins, losses = [t["pnl"] for t in ts if t["pnl"] > 0], [t["pnl"] for t in ts if t["pnl"] <= 0]
    weeks = sorted({r["week"] for r in opps})
    wk_index = {w: i + 1 for i, w in enumerate(weeks)}
    ep = EP.loss_episodes(ts, "week")
    w = ep["worst"]
    d = dict(asset=asset, trades=len(ts), long=sum(1 for t in ts if t["side"] == 1), short=sum(1 for t in ts if t["side"] == -1), wins=len(wins), losses=len(losses), net=sum(t["pnl"] for t in ts),
             gross_wins=sum(wins), gross_losses=sum(losses), mean_win=statistics.mean(wins) if wins else None, mean_loss=statistics.mean(losses) if losses else None,
             profit_factor=(sum(wins) / -sum(losses)) if losses and sum(losses) else None, direction=EP.direction_profile(opps, asset), regimes=EP.regime_profile(ts),
             week_episodes=ep, worst_week_number=wk_index.get(w["unit"]) if w else None, worst_week=EP.concentration_within(ts, "week", w["unit"]) if w else None,
             leverage=EP.leverage_profile(ts, fixture.fixed_1x() if fixture else None), replay=EP.no_stacking_replay(ts), uncertainty=EP.uncertainty_groups(opps, asset))
    if d["worst_week"] and d["worst_week"]["worst_day"]:
        d["worst_week"]["worst_day"]["utc_date"] = utc_day(d["worst_week"]["worst_day"]["day_index"])
    if fixture:
        m, wks = fixture.members()
        d["costs"] = fixture.costs()
        ys = {t["slot"]: t["y"] for t in ts}
        order = [int(r["Slot"]) for r in sorted(fixture.rows, key=lambda r: int(r["Slot"]))]
        d["consensus"] = EP.consensus(m, wks, outcomes=[ys[s] for s in order if s in ys] if all(s in ys for s in order) else None)
    else:
        d["costs"] = dict(status=EP.UNAVAILABLE, reason="gross P&L and modelled fees are not recorded in the primary rows")
        d["consensus"] = dict(status=EP.UNAVAILABLE, reason="per-member probabilities are not recorded in the primary rows")
    return d


def _chk(cid, derived, expected, tol=TOL):
    ok = (derived == expected) if not isinstance(expected, float) else (derived is not None and abs(derived - expected) <= tol)
    return dict(check=cid, derived=derived, audit=expected, agrees=bool(ok))


def reconcile(opps, fixture, asset="ETH"):
    """Compares the discovery with the audit fixture. Returns the checks and the discovery."""
    d = discover(opps, asset, fixture)
    rows = fixture.rows
    f = lambda k: [float(r[k]) for r in rows]
    cs = dict()
    for r in rows:
        g = cs.setdefault(r["Regime"], [0, 0, 0.0])
        g[0] += 1
        g[1] += r["Raw direction correct"] == "True" and 0
        g[2] += float(r["Net USD"])
    net = f("Net USD")
    audit_wins = [x for x in net if x > 0]
    audit_losses = [x for x in net if x <= 0]
    wkn = {}
    for r in rows:
        wkn[int(r["Week"])] = wkn.get(int(r["Week"]), 0.0) + float(r["Net USD"])
    top_week = min(wkn, key=wkn.get)
    days = {}
    for r in rows:
        if int(r["Week"]) == top_week:                                                  # the discovery looks for the worst day INSIDE the worst week, so the audit is asked the same question
            days[r["Entry UTC"][:10]] = days.get(r["Entry UTC"][:10], 0.0) + float(r["Net USD"])
    audit_day = min(days, key=days.get)
    cs_lev = {}
    for r in rows:
        g = cs_lev.setdefault(int(r["Leverage"]), [0, 0.0])
        g[0] += 1
        g[1] += float(r["Net USD"])
    reg_d = d["regimes"]["by_regime"]
    keep = [float(r["Net USD"]) for r in rows if r["Keep earliest nonoverlap"] == "True"]
    both = [float(r["Net USD"]) for r in rows if r["Original missing-input gate"] == "TRADE"]
    new = [float(r["Net USD"]) for r in rows if r["Original missing-input gate"] != "TRADE"]
    checks = [_chk("trades", d["trades"], len(rows)), _chk("all_long", d["long"], sum(1 for r in rows if r["Side"] == "LONG")), _chk("short", d["short"], sum(1 for r in rows if r["Side"] != "LONG")),
              _chk("wins", d["wins"], len(audit_wins)), _chk("net", d["net"], sum(net)), _chk("gross_wins", d["gross_wins"], sum(audit_wins), 0.01), _chk("gross_losses", d["gross_losses"], sum(audit_losses), 0.01),
              _chk("profit_factor", d["profit_factor"], sum(audit_wins) / -sum(audit_losses), 0.001),
              _chk("worst_week_number", d["worst_week_number"], top_week), _chk("worst_week_net", d["week_episodes"]["worst"]["net"], wkn[top_week], 0.01),
              _chk("worst_week_trades", d["week_episodes"]["worst"]["trades"], sum(1 for r in rows if int(r["Week"]) == top_week)),
              _chk("net_without_worst_week", d["week_episodes"]["net_without_worst"], sum(net) - wkn[top_week], 0.01),
              _chk("worst_day", d["worst_week"]["worst_day"]["utc_date"], audit_day), _chk("worst_day_net", d["worst_week"]["worst_day"]["net"], days[audit_day], 0.01),
              _chk("no_stacking_trades", d["replay"]["no_stacking"]["trades"], len(keep)), _chk("no_stacking_net", d["replay"]["no_stacking"]["net"], sum(keep), 0.01),
              _chk("legacy_both_trades", d["uncertainty"]["also_accepted_under_legacy"]["trades"], len(both)), _chk("legacy_both_net", d["uncertainty"]["also_accepted_under_legacy"]["net"], sum(both), 0.01),
              _chk("newly_accepted_trades", d["uncertainty"]["newly_accepted"]["trades"], len(new)), _chk("newly_accepted_net", d["uncertainty"]["newly_accepted"]["net"], sum(new), 0.01)]
    for reg, (n, _, tot) in cs.items():
        checks.append(_chk(f"regime:{reg}:trades", reg_d.get(reg, {}).get("trades"), n))
        checks.append(_chk(f"regime:{reg}:net", reg_d.get(reg, {}).get("net"), tot, 0.01))
    for lev, (n, tot) in cs_lev.items():
        checks.append(_chk(f"leverage:{lev}:trades", d["leverage"]["by_leverage"].get(lev, {}).get("trades"), n))
        checks.append(_chk(f"leverage:{lev}:net", d["leverage"]["by_leverage"].get(lev, {}).get("net"), tot, 0.01))
    fx = d["leverage"]["fixed_1x"]
    checks.append(_chk("fixed_1x_net_from_fixture", fx.get("net"), sum(f("At 1x USD")), 0.01))
    gates = {}
    for r in rows:
        if r["Original missing-input gate"] != "TRADE":
            gates[r["Original missing-input gate"]] = gates.get(r["Original missing-input gate"], 0) + 1
    checks.append(_chk("legacy_rejection_reasons_of_newly_accepted", d["uncertainty"]["legacy_rejection_reasons_of_newly_accepted"], gates))
    return dict(checks=checks, all_agree=all(c["agrees"] for c in checks), discovered=d,
                limits=["gross/fee split, the fixed 1x alternative and per-member probabilities come only from the audit fixture and are not in the primary rows",
                        "no leveraged P&L was scaled; the 1x figure is the fixture's own position-specific result",
                        "independent opportunities, not a continuous account"])
