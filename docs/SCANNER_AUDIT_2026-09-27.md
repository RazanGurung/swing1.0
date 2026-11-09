# Scanner implementation audit — 2026-09-27

The audit found correctness and lifecycle defects in the live scanner. The fixes below are implemented in this workspace. The scoring weights and grade thresholds remain heuristic; passing implementation tests does not validate a trading edge.

## Scope

Reviewed the scanner classifier and universe adapter, DOM renderer, candle hydration and cache lifecycle, market snapshot ingestion, flow producers, Jev integration, observation capture, Go observation journal/HTTP handler, Python reference model, and historical validation harness. No orders were submitted and no running server was restarted.

## Findings and fixes

| Priority | Defect | Implemented correction |
| --- | --- | --- |
| High | The scanner hydrates up to 80 markets into a cache limited to 51, causing eviction/refetch churn. | Capacity is now 131: 80 scanner sources, 50 watchlist sources, and the active source. Capacity remains bounded. |
| High | Completed candle sources never expire for background scanner markets. Watchlist queue changes can also discard scanner work. | Revalidate scanner sources after 15 minutes; preserve work desired by either consumer. Failed refreshes use bounded backoff, settling at five minutes. |
| High | Existing candle rows always win over a newly fetched authoritative snapshot, so historical corrections and refreshed partial bars can be ignored. | Only rows changed during the request override its result. Aborted background requests cannot commit. |
| High | VWAP/VP cache identity checks only six trailing bars; unchanged cached indicators can survive stale or evicted history. | Compare the full 540-bar calculation window, include candle close identity, expire cached calculations, clear values after source eviction, and require consecutive 4h buckets. |
| High | Cached whale flow and whale markers can influence scores indefinitely. A $5,000 large trade can become a whale marker. | Flow requires a newest-trade timestamp within one hour and an accepted subscription snapshot from the current connected market-socket epoch. Markers require at least $100,000 notional and a timestamp within one hour. |
| High | Cached Jev bonuses/friction and toxic halts have no scanner expiry. Jev's short-horizon profile can be labeled monthly. | Jev inputs expire after 60 seconds; toxic halts expire at their cooldown. Remove the substitution of Jev profile levels for a monthly profile. |
| High | Completed liquidation events can be counted as future resting stop pools. A cleared cluster is called a reversal solely from proximity. | Executed liquidations only support rejection evidence. Cleared clusters require a price rejection across the level, valid positive notional, and a nonfuture clear time. Cascade and upward magnet weight boosts are symmetric. |
| High | Stale CVD can be restored through the indicator fallback. A measured zero in a Map can disappear through a truthiness lookup. | The timestamped scan owns CVD in universe evaluation; preserve zero using nullish lookup. |
| Medium | Cached market snapshots remain rankable indefinitely, invalid prices are accepted, and live prices can disagree with the displayed 24h change. | Stamp rich snapshots at ingestion; exclude them after five minutes. Expire mids after one minute, fall back to the snapshot mark, and recompute change against the snapshot's implied previous-day price. Reject invalid/unpriced markets. |
| Medium | An upside-extension fade can receive a Jev BUY alignment bonus even though its setup direction is bearish. | Use the resolved setup direction for Jev alignment and friction. Bound conviction to [0, 1]. |
| Medium | Observation projection drops whale direction/grade/notional, candle readiness, and flow timestamps, and discards the newest liquidations in a full buffer. | Preserve those fields and all 200 live liquidation records; mark truncated arrays explicitly; stamp the scanner revision. Add a captured-input classification replay regression. |
| Medium | Observation requests can overlap after the retry cooldown; projection failures can reject an unawaited promise; records can exceed the server's individual size limit. | Serialize requests, abort after 30 seconds, catch projection errors, enforce the 256 KiB record limit, and use one capture clock for the evaluation and sample bucket. |
| Medium | Scanner work can run every animation frame during active streams. | Coalesce automatic evaluations to one per second. Explicit user renders remain immediate. |
| Medium | Malformed OHLCV can corrupt VWAP; inconsistent profile levels can generate impossible boundary signals. | Require finite valid high/low/close/volume values and ordered positive VAL/POC/VAH levels. |
| Low | Below-VWAP telemetry loses its minus sign. Some explanations assert evidence that the inputs do not establish. | Preserve the sign; describe CVD divergence and volume compression as candidates; explain closed-market reference gaps and incomplete lifetime range coverage. |

## Validation

- Baseline: 76 scanner frontend tests and 54 Python tests passed before changes. Existing coverage did not expose the defects above.
- Regression coverage includes expired flow/Jev/CVD/snapshots, small whale prints, measured-zero CVD, historical corrections, stale candle indicators, liquidation pool semantics, live price/change consistency, observation replay/concurrency, render coalescing, source revalidation, and 80-market cache retention.
- Full frontend suite: **162 files / 1,416 tests passed**. Final focused rerun: **8 files / 183 tests passed** after the last changes. Python: **54 tests passed**, including shared classifier parity. Go scanner-observation service and HTTP tests passed. The production frontend build passed.
- A synthetic Node benchmark with 80 markets and 3,600 4h bars each measured approximately 22 ms median, 63 ms p95, and 91 ms maximum across 20 evaluations. This includes cold and warm work and ran alongside tests; it is not a browser latency guarantee. It supports avoiding evaluation on every market tick.

## Remaining limits

- Scores are activity/confluence heuristics, not probabilities or expected returns. Correlated factors (price extension, VWAP distance, and profile distance) can jointly increase the confluence score. This audit does not retune weights without outcome evidence.
- The forming 4h bar remains a live estimate and can change before close. Flow is the backend's latest-trade sample window; the one-hour freshness gate does not convert it into a one-hour volume sum.
- Scanner candles cover at most 80 prioritized markets. Markets beyond that limit, newly listed markets, and histories with missing buckets can retain provisional coverage. Missing optional streams are not equivalent to confirmed absence of activity.
- Range extremes describe available stored history and any configured extremes cache, not a guarantee of complete lifetime prices. Volume profiles are OHLCV estimates rather than trade-by-trade profiles. Estimated VWAP bands and the `VOL SQUEEZE` label are heuristic proxies.
- Jev is optional and can be available only for recently queried markets. Its freshness gate prevents indefinite persistence; optional-input coverage can still differ across markets.
- Rich snapshot expiry measures receipt age. If the server repeatedly returns old cached contents without source timestamps, the browser cannot establish upstream freshness from receipt time alone. Legacy untimestamped inputs are retained for compatibility in some pure-function interfaces.
- Closed-session stock reference gaps can reflect information released while the cash market is closed. They are not directly executable arbitrage prices.
- The Go observation journal is mutex-protected, bounded, deduplicated per bucket/coin, and synced on append. It stops recording at its configured size limit (default 256 MiB); automatic rotation is not implemented. Capture failure does not stop scanner rendering. Truncated observations are marked and must not be treated as exact replay inputs.
- The Python classifier parity fixtures validate shared scoring cases. Its offline universe adapter and the reduced historical backtest do not reproduce browser hydration, source availability, or all live streams. Existing backtest results do not establish live predictive validity.
- Validation here is automated and synthetic; a long-running live-browser reconnect/soak test was not performed.

The larger shared cache trades additional bounded memory for eliminating hydration churn. Freshness gates can lower scores or remove cards that previously persisted on stale evidence. Contiguous-history checks can make previously shown long-horizon inputs unavailable until missing bars are filled.
