# Portfolio accounting

Each portfolio is an event-sourced ledger. State is rebuilt by replay (`portfolio.replay`) and `portfolio.reconcile` proves equity = initial capital +
realized results - reserved margin + unrealized; the published `health.json` carries the result for every portfolio.

* Margin is reserved when a position is opened and released at settlement. Positions cannot exceed available cash.
* Fees (5 bp each side), slippage (1 bp) and hourly funding come from Central's pinned mechanics via the shared library. At decision time an unobserved funding rate uses a stated conservative assumption (1 bp per 8h) and is flagged; settlement uses only observed rates, and a position with missing evidence is UNRESOLVED rather than given an invented result.
* Isolated margin: a liquidated position loses at most its margin. Where the library sizes margin from the fill price, net PnL is clipped to minus the reserved margin
  and flagged `CLIPPED_TO_RESERVED_MARGIN`.
* A position whose entry plan has not filled counts as zero unrealized and is shown as "entry pending".
* `UNRESOLVED` positions (missing market evidence) keep their margin reserved and are excluded from performance, never counted as a zero.
* Ledger events are unique per (position, kind): a position cannot settle twice. Settlement writes the result and the ledger event in one transaction.
* The primary can be replaced only by the lifecycle's promotion; the previous primary is kept as a comparison portfolio.
