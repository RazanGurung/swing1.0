# Sampled whale wallet positions — October 8, 2026

Subsequent [wallet audit](WHALE_POSITION_AUDIT_2026-10-08.md) fixes the initial
additions-only direction rule described below. Current schema 2 uses signed net
changes including small reductions; it adds strict metadata, replay and backoff
guards. The provider research remains applicable. This document retains the
initial implementation’s dated methods and verification; use the audit for
current inference rules, release assets and test counts.

The scanner now compares public signed wallet positions over time. It reports
sampled wallets adding LONG or SHORT, separate reductions, coverage and age.
This answers whether observed wallets increased exposure on Hyperliquid; it
does not establish their intent, exposure on other venues, or a future move.

Initial diagnostics revision: `2026-10-08-wallet-positions`.
Current audited revision: `2026-10-08-wallet-audit`; see the audit linked above.

## Provider research and decision

Research checked October 8, 2026. Free dashboard access and free integration
capacity differ. The decision below concerns this dashboard's live scanner.

| Source | Verified access and limitations | Assessment |
|---|---|---|
| [HyperTracker](https://hypertracker.io/) | Free dashboard; free API has 100 tokens/day. Larger API allowances and streaming are paid. | Useful wallet/cohort discovery; the free quota is too small for continuous polling of multiple wallets. |
| [XOOMAR](https://xoomar.com/markets/api/whales) | Free API: 10 requests/minute without a key, 30 with a free key; updates every five minutes. Returns shortened addresses and USD notional at entry. | Useful slower cohort context. Its documented fields cannot establish precise signed quantity growth for a uniquely identified wallet. A live BTC response confirmed that schema. |
| [CoinGlass](https://docs.coinglass.com/reference/hyperliquid-whale-position) | Whale-position API covers positions above $1M, requires Startup or higher, excludes Hobbyist. | A capable paid integration; free browser access does not establish free API access. |
| [HyperScan](https://hyperscan.online/methodology) | Public-API-based wallet discovery and position comparisons; documented coverage excludes HIP-3 stocks and commodities. No documented free integration API was verified. | Useful methodology and manual research, but cannot replace the terminal's mainnet + xyz coverage. |
| [Hyperliquid public API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals#retrieve-users-perpetuals-account-summary) | `clearinghouseState` returns signed `szi`, asset identity and exchange timestamp; main and xyz states are queried separately. Public reads require no signing key. | Selected for fresh, independently checkable position evidence. |

This is an engineering assessment, not a measured comparison of forecast
accuracy or provider uptime. Vendor marketing claims about profitable wallets
and predictive signals have not been independently validated. Broader third
party cohorts could improve discovery later; they are not integrated here.

## Evidence calculation

Public [trade messages](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions)
include buyer and seller addresses. A fresh observed print of at least $100K
admits those addresses into a bounded sample. Both sides are tracked: a public
buy alone cannot prove a long was opened rather than a short closed.

For signed base quantities before `b` and after `a`, with the same fresh price
`p` applied to both endpoints:

```text
long change  = (max(a, 0)  - max(b, 0))  * p
short change = (max(-a, 0) - max(-b, 0)) * p
```

Positive components are additions; negative components are reductions. A flip
closes one side and opens the other. Price-only revaluation creates no growth.
An addition reversed by the latest sample cancels from net growth. Components
below $50K per wallet are omitted; this is a noise threshold, not a calibrated
prediction rule. LONG or SHORT means additions on that side exceed the other
by 25%; otherwise the evidence is mixed or has no qualifying additions.

The card can display additions; its detail shows coverage, age, reductions and
up to three largest observed changes with before/after signed quantities.
Hovering a wallet row exposes the full address and comparison timestamps.
Opposing eligible growth adds a conflict and retains WATCH. Matching growth
does not promote a candidate or add intensity points. Existing numeric factor
scores and weights remain unchanged.

## Bounds, freshness and stability

- At most 24 wallet/DEX pairs, 100 observed coin identities per pair and 12
  observations per pair; account responses are capped at 1,000 positions and
  two megabytes. No persistent wallet-history cache is added.
- One read every 2.5 seconds, at least 60 seconds between attempts per pair;
  up to 24 reads/minute. At the documented weight of two per account-state
  request, this is at most 48 weight/minute through the existing enrichment
  lane and process-wide limiter. See [exchange limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits).
- REST reads run off the WebSocket read pump with an eight-second timeout;
  no additional user WebSocket subscriptions or private keys are required.
  HTTP 429 applies shared backoff. Other failures preserve unknown status.
- Eligible comparisons need two exchange snapshots at least 30 seconds apart;
  latest state and valuation quote must be no more than 90 seconds old.
  Histories cover up to ten minutes; gaps above three minutes reset baselines.
- Wrong asset/DEX, malformed, missing, stale and nonfinite data are rejected.
  Only a valid complete response can establish an absent position as flat.
  Coverage explicitly distinguishes ready, partial, warming, stale and
  unavailable; missing evidence is never interpreted as zero exposure.
- The worker belongs to the market manager lifecycle and stops on shutdown.

These are large-print participants, not an exhaustive or skill-ranked whale
population. Busy market makers can dominate discovery. Positions opened before
the initial baseline are not proven additions. Wallets can have different
comparison spans, and hedges elsewhere remain unknown. Restarting the backend
starts new baselines. Neither screenshots nor these correctness checks prove
predictive accuracy.

## Initial implementation verification (before the audit)

| Check | Result |
|---|---|
| Full frontend | 180 files / 1,662 tests passed |
| Full Go race suite / vet | Both passed; final websocket race package also passed after the arithmetic overflow guard |
| Python scanner/backtest | 84 tests passed; legacy metadata-absent score parity preserved |
| New position tests | Nine Go test functions, including 441 exhaustive signed-quantity conservation cases; ten JavaScript growth tests and three detail tests |
| Public API contract probe | Trade messages exposed buyer/seller addresses; main and xyz account-state responses carried fresh timestamps and valid empty position arrays |
| Signed release | `make release` and `codesign --verify --strict` passed |
| Smoke harness | All 12 tests passed |
| Stable Chrome 155.0.8059.39 | 19/19 scanner checks passed on the repeat; 23 samples; 0 page exceptions; background evaluation and resume passed |
| Live wallet detail | Hover handler rendered visible wallet evidence for BTC; status `partial`, 10/24 wallets verified, 3 signed before/after previews |

At the final browser sample, one card carried position metadata and
that card had eligible comparisons. Source recovery reached
39/39 candle sources. Live
comparisons included actual wallet quantity changes; they were not injected
fixtures. The initial four-minute run passed 18/19 checks, including both new
wallet gates, but peaked at 31/39 verified candle sources and ended at 25/39;
several restored source proofs expired while tail revalidation remained pending.
All checks passed on the repeat run. The gate was not relaxed. These runs check wallet delivery and
correctness but do not establish full market coverage or forecast accuracy.
The detail was checked by invoking the existing hover handler; an
initial synthetic focus probe did not open it. Keyboard and detail unit tests
remain passing. No live trading actions were performed.

The Python reference and candle-only simulator do not replay this live wallet
tracker. The 84 Python tests verify the existing score path without wallet
metadata; wallet-specific behavior is checked by Go, JavaScript and the browser.
The 441 exhaustive signed-quantity cases establish arithmetic conservation,
not market calibration. No production weight fitting was performed.

Entry assets for that initial implementation: `main-66TJYAN2.js` and `styles-RSU76QPI.css`.
The normal operator server was left running. Restart the launcher and refresh
the page to load the new backend and frontend together.

## Files and cleanup

Backend tracker: `internal/handlers/websocket/whale_positions.go`, integrated
through the manager lifecycle and additive `_flow.whalePositionGrowth` metadata.
Frontend normalization, conflict handling and rendering are covered by the
new maintained wallet-growth/detail tests. The existing scanner live smoke
also checks delivery and freshness of the position metadata.

Owned Chrome downloads, raw smoke reports, temporary staging and the Vitest cache
were removed after verification. Maintained regression tests, application
dependencies, active data and release graphs remain. A small source rollback
archive is retained outside the project at
`/private/tmp/pez-whale-position-rollback-20261008.zip`.

Cleanup removed 604.00 MiB of apparent file bytes, principally
from the browser download outside the project. The project removal was the
disposable Vitest cache; maintained tests and release assets were retained.
