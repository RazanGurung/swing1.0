# Data contract

Three times are never conflated: the market **event** time, the time JEV could first **use** the observation (availability), and the time JEV first **stored** it (`first_seen_ms`).

* **Candles**: available at the candle's own `close_ms + 1 + 30 min` (protocol), whatever the interval; availability uses the row's own close, so a native monthly candle is not treated as a calendar month.
  The venue is `UNRECORDED` in the canonical store (reported, never assumed); recovered rows carry `HYPERLIQUID`.
* **Native grids (verified against the deployed archive).** Weekly candles open on **Thursday** 00:00 UTC (epoch-aligned) in the exchange data, the recovered extension and the canonical archive;
  they are never shifted. Monday weeks exist only as `1w_monday` candles **derived** from complete daily history (`derived.py`, flagged `DERIVED_NOT_NATIVE`). Monthly candles keep the archive's native
  30-day source timestamps: they are reported (spacing, discontinuities) but **not** reinterpreted as calendar months and no completeness is claimed.
* **Input generation.** `CandleSource.pin()` fixes the active hot snapshot (name, save time) and the cold archive as it stands (`seen` ceiling, row count). Cold rows stored later are filtered by
  `seen`; a snapshot swap or a replaced/removed pinned row raises `GenerationChanged` and the run stops. The generation id is part of every experiment's configuration digest.
* **Recovered extension** (`/home/rajan/hl-history-20261228/history.sqlite`, schema confirmed by Codex: `bars(k,t,row,retrieved_ms,prospective)`, `funding(c,t,h,rate,premium,retrieved_ms,live_rule_exception,prospective)`).
  Bars merge only before the canonical first open (re-checked every read); live wins an overlap; disagreements, off-grid, malformed and prospective-flagged rows are quarantined; the first bar of a series may be
  partial. Funding: only events strictly below the live minimum hour, `live_rule_exception=1` skipped, one rate per settlement hour, no synthesised zeros, **actual source spacing preserved** (eight-hour through
  2023-06-08, hourly after) and the three source-confirmed missing hours (2023-07-02 20:00, 2023-08-23 20:00, 2024-08-15 13:00 UTC) reported as source gaps. A recovered funding rate's availability is
  **assumed** to be its exchange timestamp (`EVENT_TIME_ASSUMED`, `availability_verified: false`); `retrieved_ms` is the backfill time and is never availability.
* **Evidence levels**: LEVEL_1_CANDLE (bounded intervals), LEVEL_2_ENHANCED, LEVEL_3_EXECUTION (marks, books, funding). Recovered history can supply LEVEL_1 only; it contains no mark paths or executable liquidity.
* **Replay tables**: `rp_*` in `replay.db` (append-only). Market data is referenced by manifest and digest, never copied.
