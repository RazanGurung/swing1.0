# Margin and sizing protocol

Margin is explored along three families and chosen by learned policies; none of them can place a real order.

## Families

* **Fixed margin** - a grid of 12 amounts, 25..1000 USD. Settles the question "how much of the account at risk of total loss".
* **Fixed notional** - 500, 1000, 2000, 5000 USD of exposure. Higher leverage then means *less* margin for the same exposure, isolating what leverage changes (liquidation distance, cost of capital).
* **Equal risk** - margin chosen so that a stop at 2 sigma loses 0.5%, 1% or 2% of reference equity (10,000 USD). Leverage then changes only the liquidation distance and the margin tied up.

Limits: margin 10..1500 USD per position; reference equity 10,000 USD; base margin 500 USD for the leverage-only policy.

## Policies (versioned, immutable once registered)

| Policy | Chooses | Held fixed |
|---|---|---|
| `leverage@1` | leverage 1..20 | margin 500 USD |
| `margin@1` | margin on the grid | leverage 3x |
| `joint@1` | leverage and margin together (grid family) | - |
| `equal_risk@1` | leverage in the equal-risk family | risk fraction by the policy |
| `frozen_champion@1` | identical to `joint@1`, **never changes** | - |
| `adaptive_champion@1` | starts identical to `joint@1`, replaceable only through a validated challenger promotion | - |

A decision is `TRADE`, `NO_TRADE` (no cell had enough evidence or a positive utility), `NOT_ELIGIBLE`, `CAPITAL_UNAVAILABLE` (not enough free equity) or `INSOLVENT`.
Each decision stores its context, the chosen cell, its estimate and the utility components, so it can be reconstructed exactly.

## Utility

```text
utility(cell) = mean_net - lambda_dd * downside - lambda_liq * P(liquidation) * margin/reference - lambda_unc * standard_error
```

with `mean_net` the recency-weighted, hierarchically shrunk estimate (see LEARNING_PROTOCOL). A cell is chosen only if its effective sample size is at least `min_n_eff` and its utility exceeds the
`hurdle`. Otherwise the policy does not trade. Higher leverage is never preferred because it is higher: its liquidation and uncertainty terms are charged at the same rate as everything else.

## Portfolios (all start at 10,000 USD, all isolated)

Fixed 1x, 2x, 3x, 5x, 10x, 15x, 20x at 500 USD margin; conservative (1x, smallest regular margin); no-trade; dynamic leverage; dynamic margin; joint; equal risk; frozen champion; adaptive
champion; plus up to four challenger portfolios that exist only while a challenger is in prospective shadow testing. Capital is event-sourced (`RESERVE_MARGIN`, `RELEASE_MARGIN`, `BOOK_PNL`);
`portfolios.reconcile` re-derives every balance from the events and the dashboard reports any difference.
