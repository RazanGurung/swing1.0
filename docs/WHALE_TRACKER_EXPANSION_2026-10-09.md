# Whale wallet evidence expansion — October 9, 2026

Implemented the first increment from the [expansion review](WHALE_TRACKER_EXPANSION_REVIEW_2026-10-09.md): sampled exposure, participation breadth, concentration, explicit comparison periods, full wallet inspection and a position-transition feed. Diagnostics revision: `2026-10-09-wallet-context`.

## Behavior

Scanner detail shows current sampled long/short holdings, exposure coverage, wallets adding/reducing each side, material opens/closes/flips, the largest qualifying addition's share, and net side change excluding that contributor. Each wallet exposes its complete selectable address, signed quantities and actual UTC observation interval. Expanded inspection and address selection survive live refreshes.

Current exposure can use one fresh successful account observation. A comparison requires two valid observations separated by at least 30 seconds. Failed, stale and warming observations remain visible with their status; they do not become zero holdings or directional evidence. Both comparison endpoints use the same fresh price, preventing price revaluation from becoming a size-change claim.

Independent `whalePositions` market messages deliver complete snapshots at most once every ten seconds to accepted trade subscribers. Connection epochs, revisions, timestamps and membership guard the separate frontend wallet cache. Compact trade annotations remain compact. A wallet update does not renew taker-flow freshness or claim market-stream recovery. Schema 2 net-growth rules and scanner scoring weights remain in force.

FEEDS now includes material observed opens, additions, reductions, closes and flips. Events use adjacent observations, require at least $50,000 of one side's size change, deduplicate by coin/address/observation endpoints and expire after ten minutes. Retention is bounded to 100 events globally and 20 per coin; the browser displays the newest 50. Baseline reads, replayed observations and outage resets do not invent transitions. These are observed position changes, not reconstructed executions.

No extra account polling was added. Discovery and native/xyz sampling retain their existing limits. Pins, persistent history, fixed-horizon comparisons and trader outcome evaluation remain future work in the [roadmap](ROADMAP.md).

## Verification

| Check | Result |
|---|---|
| Frontend | 182 files / 1,694 tests passed |
| Python | 166 tests passed |
| Go | Full race suite and vet passed |
| Release | `make release` passed; strict signature verification passed |
| Smoke script syntax | Node and shell checks passed |

Regression coverage includes warm-up/failure/staleness, exposure arithmetic, concentration and breadth, reversals, gaps, replays, expiry/caps, no-trade delivery, accepted subscriptions, connection epochs, compact/full cache ownership, wallet selection and feed deduplication.

On Apple M1, the capped full-sample serialization benchmark measured 0.058 ms/op, 29,915 bytes/op and 379 allocations/op over 200 iterations. The existing capped trade-annotation benchmark measured 0.080 ms/op. These are isolated benchmarks, not end-to-end latency guarantees.

## Live verification

The final complete isolated run, `live-smoke-20261009T163406Z`, passed all gates:
12 harness tests, readiness/health, eight recovery checks, 341 chart checks,
25 scanner checks, 16 orderbook checks and unchanged artifact hashes. Browser:
Opera 136 / Chromium 152.0.7977.134, accessed through CDP on port 9223.

The scanner ran for six minutes, including a real one-minute background/resume
cycle. All 38 candle sources verified. BTC detail exposed all eight sampled
wallet addresses and fresh exposure. During a final 25-second probe, 44 incoming
browser trade messages were withheld while actual independent wallet messages
continued: two frames arrived, BTC's wallet revision advanced and three real
transitions appeared in FEEDS. No scanner page exceptions occurred. Backend
polling and discovery continued normally during that browser-only probe.

The initial four-minute run, `live-smoke-20261009T162434Z`, passed 24/25 scanner
checks and every other live gate. Its existing source-recovery gate reached
25/38, below the required 90%. All five new wallet checks passed, including 12
inspectable BTC wallets and 19 transitions. The retest used the identical signed
release and acceptance criteria with a longer warm-up. The runner now honors
`PEZ_SCANNER_SMOKE_MS` and `PEZ_SCANNER_SMOKE_BACKGROUND_MS` overrides instead of
overwriting them; neither override changes acceptance thresholds.

## Compression cleanup

Archived and hash-verified 825 disposable files outside the project, then
removed them: 792 obsolete hashed assets (15.23 MiB), 26 raw smoke report files,
six Finder metadata files and one Vitest cache file. Total reclaimed: 22.38 MiB.
The reversible archive, including both raw live runs, is
`/private/tmp/pez-HL297-whale-cleanup-20261009.zip` (9.78 MiB).

Retained the current entry graph and three prior graphs, including the current
operator release, together with their compressed variants and all small CSS
entries. All 429 retained asset hashes are unchanged and all referenced imports
resolve. Gzip variants and all 143 Brotli variants decode exactly; no source maps
remain. `web/dist` is now 6.87 MiB. Source, maintained regression tests, vendor,
installed dependencies, signed binary, saved candles, credentials, settings and
trade records are preserved. The existing operator server remained healthy
after cleanup. Selected pre-edit source files are separately retained in
`/private/tmp/pez-whale-expansion-before-20261009.zip`.

## Release and activation

Current entry assets: `main-R3FFVNLK.js`, `styles-Y6Y5QSMN.css`. JavaScript/CSS are minified; release assets have Brotli and gzip variants and no source maps. The compressed HTML was verified to decode exactly to its source.

The existing port 5001 operator process remains running. Restart the normal launcher and refresh the browser to activate the rebuilt backend and frontend together. Isolated smoke uses port 5002 and a separate browser profile without copied credentials or bot state; funded trading is outside this change's verification.
