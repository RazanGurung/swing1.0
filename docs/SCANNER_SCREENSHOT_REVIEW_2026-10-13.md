# Scanner operator screenshot review — October 13, 2026

The operator reported running on `127.0.0.1:5001` and supplied screenshots at
12:47:03 and 12:53:26 PDT. The BTC and HYPE readings are internally consistent
with the current implementation. The following checks reproduce the displayed
arithmetic and explain the evidence labels; they do not replay the underlying
live candle, position or news responses.

This follow-up changes documentation only. It introduces no scanner rules,
weights, release rebuild or new live smoke. The full regression and isolated
release acceptance remain the dated results in the
[repair report](SCANNER_REPAIR_2026-10-13.md) and
[repair evidence](SCANNER_REPAIR_EVIDENCE_2026-10-13.json).

## BTC: support hypothesis with opposing large trades

At 12:47, BTC is about $83,133, +0.46% over 24 hours, slightly above weekly
AVWAP around $83,074. `LONG / VWAP SUPPORT` is a support/bounce hypothesis.
The qualifying large-trade sample shows $315.53K selling and no buying;
`MIXED · opposing whale flow` correctly leaves it WATCH. The broader ALL
taker sample is approximately balanced and remains separate context.

The visible factors reproduce intensity **67**:

| Factor | Input |
|---|---:|
| Price extension | 5 |
| Liquidations | 0 |
| Volume | 51 |
| Funding | 4 |
| VWAP | 83 |
| CVD | 38 |
| Large trades | 56 |
| News | 35 |
| Volume profile | 5 |
| Pool/session gap | 0 |

Funding score 4 follows the displayed predicted hourly funding of approximately
0.0013%; ordinary funding stress is omitted from detail below its display
threshold but remains in the numeric basket. The weighted basket, dominant
factor and activity multiplier produce 67. This is intensity, not a 67% success
probability. BTC's oscillator −0.257 remains distance context and does not
create a signed-volume opposition flag.

Monthly and quarterly AVWAP matching is expected in October: both anchor at
October 1, 00:00 UTC. Scanner raw rolling VWAPs and chart rolling lines have
different calculation contracts. The chart applies Kalman smoothing to its
closed 4h source; the scanner uses unsmoothed typical-price/volume averages
and may include a fresh forming-bar estimate. Thus the visible 7D values
around $83,228 on the chart and $82,911 in the scanner are not interchangeable.
The methods explain why differences are possible; the exact screenshot
difference was not reconstructed from a frozen source payload.

## BTC: sampled wallet growth and coverage

The displayed wallet size increases from **1.22087 to 3.02921 BTC**. The
difference is **1.80834 BTC**, approximately **$150,332.73** at $83,133,
consistent with the displayed **+$150.33K long growth**.

- **2/4 growth comparisons and 4/4 holdings coverage** are compatible: all four
  sampled wallets can have fresh current positions, while only two have valid
  before/after observations. READY exposure does not imply complete growth
  comparisons.
- The visible comparison spans about 3.4 minutes, with observations 24 seconds
  old. These fit the implementation's minimum 30-second comparison and
  90-second freshness limits.
- Direction describes net changes in signed position quantities. Current
  short holdings can exceed long holdings while the measured change is LONG.
  Both endpoints use the same fresh Hyperliquid price; price appreciation alone
  cannot create an addition. Reductions, closes and flips are handled separately,
  and sub-threshold reductions still offset the net total.
- One wallet supplies 100% of the qualifying long additions; removing the
  largest addition leaves zero net growth. This is concentrated sampled
  evidence, not broad whale consensus. Wallet addresses need not be independent
  owners and positions on other venues are not observed.
- Wallet growth creates no automatic intensity bonus or candidate promotion.
  Eligible opposing net growth can add a WATCH conflict. Aligned long growth
  correctly does not erase BTC's independently opposing large-sell-flow conflict.

The wallet source is Hyperliquid clearinghouse snapshots. Revision, connection
epoch, accepted subscription and freshness guards prevent old or disconnected
observations from remaining eligible. Bybit supplies no wallet, position or
ordinary flow data.

## HYPE: monthly value-area breakdown candidate

At 12:53, HYPE is about **$81.283**, with a **−2.75%** daily move. Monthly VAL
is **$84.942**, so `(81.283 / 84.942 − 1) × 100` is **−4.3076%**. This satisfies
the existing breakdown window of 0.2%–8% below VAL with a daily move below −1%.
The monthly profile is the scored reference; the quarterly profile remains
context. A broader historical uptrend can coexist with this monthly breakdown.

The displayed factors reproduce base intensity **71**, then the shown aligned
bearish-news adjustment adds **2**, producing **73**:

| Factor | Input |
|---|---:|
| Price extension | 27 |
| Liquidations | 0 |
| Volume | 39 |
| Funding | 4 |
| VWAP | 37 |
| CVD | 78 |
| Large trades | 0 |
| News | 80 |
| Volume profile | 85 |
| Pool/session gap | 0 |
| Profile breakout weight boost | Enabled |

Jev HOLD at 53% conviction adds nothing. ALL taker flow is seller-dominated
context, not wallet growth or qualifying whale-flow confirmation. CVD −0.677
contributes distance intensity; its sign does not prove signed taker selling.

`STALE / 0/0 sampled wallets` means no usable wallet-growth reading; it does
not establish zero positions or zero participants. Wallet evidence is optional
and does not belong to the five core readiness groups. Its absence does not
automatically disqualify this price/profile candidate, and supplies neither
positive confirmation nor an opposing-growth conflict.

`SHORT / CANDIDATE` means eligible core evidence with no detected directional
conflict. It does not mean a confirmed or future sustained breakdown. The
displayed guidance correctly asks for a sustained hold below VAL. Eligible
candidate 73 precedes complete WATCH 90 because evidence priority precedes
intensity; a neutral WATCH or oscillator-only distance hypothesis may still
have a high activity score.

## Scope and final cleanup

Screenshots cannot independently attest successful polls, source provenance or
freshness, the complete runtime cache, or the exact backend binary loaded on
port 5001. New scanner labels are visible, but this is not a backend-version
verification. The BTC wallet arithmetic demonstrates a consistent visible
positive addition; it does not establish broad coverage or predictive accuracy.

**Bybit remains strictly a liquidation source throughout the codebase.** Its
permitted uses are liquidation records/display and liquidation-related
processing; discovery, mappings and diagnostics serve only that feed. It does
not supply prices, candles, books, ordinary trades/whale flow, CVD, profiles,
funding, wallets, positions or execution inputs. See the
[architecture boundary](ARCHITECTURE.md#bybit-source-boundary).

The follow-up cleanup removes disposable metadata/cache/scratch only, verifies
the retained release and source hashes, and preserves the running operator,
saved application data, dependencies and release assets required by open tabs.
The historical documentation diff was removed during the October 15 archive cleanup.
See the follow-up section of [repair evidence](SCANNER_REPAIR_EVIDENCE_2026-10-13.json)
for the final checks and cleanup record.

Final follow-up checks passed: BTC/HYPE score reconstruction, HYPE's VAL distance
and breakdown rule, BTC wallet arithmetic, all edited-document links, 170
retained release/harness hashes and 19 repaired-code hashes. Strict backend
signature verification is recorded with the follow-up evidence. Removed
regenerated Finder metadata and the temporary documentation-review backup;
no disposable Vitest cache remained. Release files and production code are
byte-identical to the verified repair stage. Prior full-suite/live results were
not rerun or relabeled as new acceptance.
