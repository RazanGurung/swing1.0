# Scanner observation capture fix — September 29, 2026

## Problem and change

Scanner evaluation, source-universe synchronization, and observation submission ran inside the card-render callback. That callback waited for `requestAnimationFrame` and checked scanner panel visibility. A background browser tab could suspend the frame indefinitely; a hidden scanner panel skipped evaluation entirely. Backend readiness and WebSocket reconnection did not establish browser-side collection continuity.

`web/src/render/scanner.js` now schedules evaluation on a wall-clock timer, retaining the existing limit of one evaluation per second. The same evaluation produces diagnostics, opportunities, and journal records even while the page or scanner panel is hidden. Card DOM updates occur only when painting is requested. Existing source maintenance supplies evaluation requests during quiet markets.

Scoring and freshness rules are unchanged. The scanner revision remains `2026-09-28-repair`, since recorded classifier inputs/outputs and replay contracts did not change. Sampling still retains the first accepted coin observation per 15-minute UTC bucket after the 30-second settle delay; later recovery does not overwrite that record.

## Verification

- New regressions: both suspended-animation-frame/background-tab and hidden-panel cases failed before the change, then passed. Repeated tick bursts coalesce; subsequent requests keep evaluating and capturing; hidden card DOM stays unchanged.
- Full frontend suite: **1,455 tests passed across 165 files**.
- Python scanner validation: **60 tests passed**.
- Production journal replay: **1,507 current-revision records**, **39,182 comparisons**, **9,042 eligibility comparisons**, **zero mismatches**. **1,525** older records were excluded.
- `make release` passed; deployed frontend entry is `main-AXZ5JVSG.js`.

## Live background capture

The isolated smoke used port **5002**, a separate Opera profile on CDP port **9223**, and copies of candle snapshots, watchlist hints, and market extremes under a disposable temporary directory. The production server on port **5001** and its journal were not modified by the smoke.

While the test page was confirmed hidden, scanner evaluations continued and complete coverage recovered from **17/44** markets to **44/44**. At **07:30:35.619 PDT**, the normal sampler saved **44 observations** for the **07:30 PDT / 14:30 UTC** bucket; **all 44** had complete core inputs. Capture was neither forced nor backfilled. The initial startup bucket retained its original **44 incomplete observations**, as expected under the first-accepted policy.

Replay of all **88** isolated observations passed **2,288 comparisons**, including **528 eligibility comparisons**, with **zero mismatches**.

The long smoke passed **13 checks with zero failures**, collecting **110 samples** from **07:16:22–07:35:07 PDT**. **93 samples** confirmed a hidden page; card DOM remained identical throughout those samples while evaluation timestamps advanced. It ended with **44/44** complete inputs, valid visible candle proof, separate history/live freshness policies, and **zero page exceptions**. Every sample loaded `main-AXZ5JVSG.js`.

Opera needed explicit target activation when checking the return to visibility; `Page.bringToFront` alone did not reliably retain tab selection between probes. The smoke harness now calls `Target.activateTarget` before bringing the app forward. A separate two-minute repeat with one background minute verified automatic restoration: **12 checks passed**, **zero failures**, **zero page exceptions**, and **44/44** sources ready throughout. This short repeat tested restoration rather than another journal boundary.

Both test browser profiles/tabs were closed, the isolated backend was stopped, and copied snapshots, raw smoke reports, temporary helpers, and the frontend test cache were removed after recording these results. Production persistence and the rebuilt release were retained.

## Journal assessment before the fix

The production audit read **3,032 observations**, spanning September 27–29 PDT. The current revision had **40 sample buckets over approximately 23 hours**, including collection gaps. **1,035** current-revision observations had complete core inputs, including **653** directional snapshots. Repeated snapshots are not independent setups. No forward-outcome labels were recorded.

At September 29 **07:00 PDT**, all **37** saved observations lacked complete core inputs. The supplied **07:07** screenshot showed complete coverage for ZEC. First-accepted bucket capture can preserve an incomplete recovery snapshot even after the visible card improves; that timing difference alone does not prove a classifier defect. The suspended-frame capture defect was independently reproduced by regression tests.

## Limits

This change improves collection while browser timers execute. Browser throttling can delay captures; page freezing, machine sleep, and stopped browsers still create gaps. Missed buckets are not backfilled, and incomplete source snapshots remain explicitly recorded. The live check is not a machine-sleep or 4h rollover test.

The journal is useful for implementation diagnostics. Reliable weight/threshold calibration still needs broader continuous coverage, forward-outcome labels, fewer overlapping examples, and chronological validation. No weights were tuned.
