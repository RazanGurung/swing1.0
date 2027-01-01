# Whale wallet tracking audit — October 8, 2026

The audit reproduced and repaired three defects, added stricter metadata
validation, and verified the rebuilt implementation. No unresolved defect was
identified within this audited scope. Acceptance concerns observed signed
positions and software correctness; whale intent, market-wide coverage and
forecast accuracy remain outside that conclusion.

Current scanner revision: `2026-10-08-wallet-audit`. Position metadata schema:
version **2**. Current assets: `main-HYHTFHAM.js`, `styles-RSU76QPI.css`.

## Findings and fixes

| Finding | Reproduced behavior | Final behavior |
|---|---|---|
| Direction ignored reductions | $100K long additions offset by $100K long reductions still reported LONG growth; $1M reductions behaved the same. | Direction uses net growth by side. Contracting or offset exposure cannot create an opposing-growth WATCH conflict. Gross additions and reductions remain separately visible. |
| Replay reduced discovery age | A valid trade replayed 80 seconds older moved the participant and coin timestamps backward. | Both timestamps advance monotonically; contradictory coin aliases are rejected. |
| HTTP-date backoff ignored | A 429 header asking for a retry about 120 seconds later produced only 60 seconds of backoff. | Both integer seconds and HTTP dates are accepted, with the existing 60–600 second bounds. |
| Metadata consistency gaps | A READY payload could claim partial coverage; additions on both sides could exceed the number of verified wallets. | Status/count, per-wallet minimum amount, signed-net bounds and plausible unreported residuals are checked. Unsupported schema or missing net totals fails closed. |

The three reproduced regressions failed before the product changes and passed
after them. Source backups remain outside the project at
`/private/tmp/pez-whale-before-audit-20261008.zip`.

## Net exposure rules

Each wallet's signed quantity is decomposed into long and short size. The same
fresh trade price values both endpoints, so price revaluation cannot become
growth. Closing a short is a reduction in short size, not a long addition.
Flips close one side and open the other. Quantity additions reversed before
the latest observation cancel from the comparison.

Gross additions/reductions shown in the detail retain the $50K per-wallet
filter. **Net totals include every eligible change**, including smaller closes.
For example, one $100K long addition and two $49K long reductions leave $2K net
long growth; they cannot produce a qualifying LONG growth label. This avoids
inflation from applying the display filter before calculating net exposure.

A side qualifies when net growth is at least $50K and at least one wallet has
a $50K addition on that side. One qualifying side must exceed the other by 25%
to receive LONG/SHORT wording; otherwise the evidence is mixed or has no
qualifying side growth. Several small additions alone do not qualify. These
thresholds are implementation heuristics and have not been fit to outcomes.

The detail exposes gross activity, signed net changes, sample counts, age and
up to three before/after wallet previews. Opposing eligible net growth can
retain WATCH. Matching growth adds no score bonus or automatic promotion.
The numeric factor weights, intensity computation and trading actions are
unchanged. The frontend recomputes direction rather than trusting the supplied
direction string.

Schema 2 adds `longNetUsd` and `shortNetUsd`. Old schema 1 has insufficient net
information and is treated as unavailable by the new reader. An old reader
also rejects the new schema. Restart the backend and refresh the page together;
there is no guessed compatibility growth signal during a mixed-version session.

## Lifecycle, source and stability review

- Checked public trade participant discovery against the documented
  [Hyperliquid trade schema](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions),
  and signed positions against the documented
  [account-state endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals).
  Native and xyz states remain separately scoped. No proxy permissions,
  credentials or signed actions were added.
- One worker, one request at a time, 2.5-second cadence, at least 60 seconds
  between attempts per wallet/DEX pair. The 24-pair cap implies at most 24
  reads/minute, through the existing enrichment lane and process-wide limiter.
  Poll fairness was checked at the full cap. No network read runs on the market
  WebSocket reader.
- Checked 90-second state/quote freshness, two observations at least 30 seconds
  apart, up to ten-minute comparisons, long-gap baseline reset, bounded HTTP
  bodies/position counts, stale/error rejection, and pointer identity before
  applying responses. A complete valid empty response can establish flat size;
  malformed or failed reads cannot.
- Reconnection epochs and flow revisions gate browser acceptance. Only accepted
  flow metadata reaches scoring; the normalizer independently checks freshness.
  Old/no metadata retains the legacy numeric scoring path.
- The stop-channel test cancels a genuinely blocked HTTP request and waits for
  worker completion. Existing duplicate-start, concurrent observation/snapshot
  and expiry tests remain passing under the race detector.
- Bounds remain 24 wallet/DEX pairs, 100 observed coins per pair, 100 valuation
  quotes globally, 12 observations per pair, 1,000 returned positions and two
  megabytes per response. Invalid numeric components cannot contribute a
  verification timestamp for an otherwise valid sample.

## Verification

| Check | Result |
|---|---|
| Full Go race suite | Passed across all packages |
| Go vet | Passed |
| Full frontend | 180 files / 1,668 tests passed on final source |
| Python scanner/backtest | 84 tests passed; metadata-absent score parity retained |
| Wallet-specific Go tests | 15 functions, including 441 single-wallet and 81 two-wallet signed conservation cases |
| Wallet-specific JavaScript tests | 15 normalization/scoring tests and four detail tests |
| Release/signature | `make release` and strict signature verification passed |
| Smoke harness | All 12 tests passed |
| Stable Chrome 155.0.8059.39 | All 20 checks passed; 23 samples; 0 page exceptions; hidden-tab evaluation and resume passed |
| Candle recovery | Final 38/38 sources verified |
| Actual wallet evidence | Visible BTC detail, status `partial`, 20/24 sampled wallets verified, 3 signed quantity previews; no injected market fixtures |

The maintained live smoke now requires a real eligible wallet comparison,
checks freshness and net-derived direction, and opens the existing detail
hover handler to verify visible net totals and coverage. Stale-only metadata
cannot satisfy the wallet gate. The normal operator server was left running;
the browser/backend smoke used isolated port 5002/CDP 9223 without copied keys
or bot state. No live trading actions were performed.

## Local annotation cost

On this Apple M1, a 200-iteration benchmark at 24 participants and 100 observed
coin identities per participant measured **91,935 ns/op (0.092 ms)**,
**16,071 B/op** and **309 allocations/op**. It measures observation, bounded
snapshot construction and metadata JSON encoding for one trade, excluding
HTTP, full-frame relay and browser work. This is a local average, not an
end-to-end latency guarantee. A maintained benchmark supports later comparison.

## Remaining limits

The sample consists of public large-print participants, not independently
classified directional whales or all Hyperliquid wallets. Busy makers and the
first active markets can dominate the fixed global sample; some markets can
remain untracked. READY describes the admitted sample, not the whole market.
This audit's real wallet comparison was BTC; nonempty xyz positions are covered
by decoder tests, not claimed as observed in this browser run.

Wallet baseline periods can differ. Additions made before the initial baseline
are not proven growth. Hedges on other venues, economic ownership across
wallets, unobserved intrainterval changes and trader skill remain unknown. The
Python reference and candle-only simulator do not replay this wallet tracker.
These checks establish implementation consistency and recovery, not predictive
calibration or trading profitability.

## Operator screenshot review October 8, 09:23–09:30 PDT

These user-supplied screenshots of the operator dashboard at port 5001 are
point-in-time qualitative checks after the audit. Their timestamps identify the
images, not synchronized feed snapshots or a new automated test run.

| Screenshot | Displayed evidence | Assessment |
|---|---|---|
| 09:23 SKHY, SHORT CANDIDATE, intensity 75 | Price $172.29, −3.69% over 24 hours and approximately 5.4% below monthly VAL $182.1. Oscillator −0.629; weekly proxy −436.18K versus −91K, with weekly price −11.64%. Recent taker flow favored buyers ($87.86K versus $32.12K), while Jev was HOLD. | The VAL-break candidate agrees with recent profile/VWAP and bearish proxy context. Short-window buying is opposing context, not proof the candidate must reverse. No sampled-wallet evidence is visible for this market in this image. |
| 09:25 LIT, SHORT WATCH, intensity 63 | Price $3.683, +4.33% over 24 hours; below several recent VWAP references but inside monthly value (VAL $3.45, POC $3.62, VAH $4.812). Oscillator −0.538; weekly proxy −1.15M versus −27.51M; weekly price +0.50%. Jev BUY at 89% conviction applies −11 intensity; taker flow $82.21K buy versus $80.11K sell is balanced. | The divergence candidate and recent resistance context support watching for rejection. Opposing Jev pressure correctly leaves SHORT WATCH, rather than establishing a confirmed profile breakdown. The 89% is the displayed Jev conviction, not an empirically verified success rate. |
| 09:30 BTC, LONG WATCH, intensity 68 | Large public-trade buys $9.67M versus sells $1.95M. Sampled positions show $6.62M gross long additions, $2.63M long reductions, approximately $3.98M net long growth and $1.90M net short growth. Coverage 13/13, displayed age 61 seconds. Recent taker flow $1.84M buy versus $1.94M sell is balanced. Weekly proxy −13.32K versus +2.58K, weekly price −6.02%; price below several recent VWAP references. | Qualifying net long growth dominates net short growth and supports the sampled LONG-growth label. Opposing weekly context and mixed public-print evidence make LONG WATCH consistent; matching wallet growth does not add a score bonus or promote the card automatically. |

### Weekly divergence interpretation

For LIT, the checked production `repriceWeeklyCvd` rule identifies a bearish
divergence candidate when weekly price rises at least 0.2% while the current
weekly proxy is negative. The displayed +0.50% and −1.15M satisfy that branch.
The label does **not** require deterioration relative to −27.51M. The current
reading is less negative, and a partial current week cannot be compared with a
completed prior week as evidence of worsening selling. The OHLCV-derived CVD
proxy does not measure signed taker flow; the detail explicitly states this.

### BTC signed position evidence and sample scope

The three visible BTC quantity previews show a long increase from 98.349 to
175.99254 BTC, a long reduction from 150.51197 to 128.79646 BTC, and a flip from
+3.92811 to −14.41563 BTC. These support separate addition, reduction and flip
handling rather than interpreting every public buy as a new long position.
Both sides grew in the sample, so dominant net long growth is not unanimous
directional activity.

Gross displayed changes use the per-wallet display threshold; signed net totals
include all eligible changes. Rounded gross rows therefore need not subtract
exactly to the displayed net rows. Coverage **13/13** means all admitted wallets
in this sample were verified, not all Hyperliquid wallets or whales. The image
does not establish synchronized baseline periods, outside-venue hedges, trader
intent or future price direction.

### Acceptance boundary

These examples support consistency of labels, conflict handling and visible
net-position explanations. Intensity 63, 68 or 75 is not a win probability.
No additional classification defect was established by these images; they do
not calibrate weights or demonstrate predictive accuracy or profitability.
This follow-up changes Markdown only. Existing audit test/build results above
remain dated evidence; no new application test, rebuild or live smoke is claimed.

## Cleanup

Temporary browser downloads, raw reports, staging and the disposable Vitest
cache were removed after recording these results. Maintained regression tests,
the small benchmark, dependencies, saved application data and release graphs
remain. The small source backup is outside the codebase.
