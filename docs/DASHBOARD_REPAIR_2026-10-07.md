# Dashboard repair — October 7, 2026

**Completed October 8:** repaired release rebuilt and verified. Full suites,
the user-shortened Chrome diagnostic, and the final live/Lighthouse follow-up
pass. Final assets: `main-7XWNPQYQ.js`, `styles-RSU76QPI.css`; signed Go 1.26.8
backend. Current Stable Chrome: **155.0.8059.39**.

**Compression cleanup (October 8):** generated evidence and downloaded test
tools were subsequently removed. This document retains the completed results;
see [cleanup and preserved gap summary](COMPRESSION_CLEANUP_2026-10-08.md).

## Changes

- Public candle responses negotiate gzip, preserve exact response bytes and
  provenance headers, and retain uncompressed responses for clients that request
  them. Private account responses and WebSocket frames are separate. A real BTC
  response decreased from 73,008 to 21,005 transfer bytes (**71.2%** savings).
- Scanner tabs now expose selection and panel relationships, support arrow and
  Home/End navigation, and keep one selected tab in the keyboard tab order.
  Scanner card accessible names derive directly from rendered contents; the
  follow-up removes an independently assembled label that still failed an
  unscored Lighthouse audit. News timestamps, scanner controls and statuses use a more readable theme text color.
- The dashboard has a main landmark. The chart library's pane-layout table is
  explicitly presentational rather than announced as a data table.
- Two saved fifteen-minute gaps were filled with **2,527 authoritative exchange
  candles**. Existing candles, original snapshot age and proof metadata were
  preserved. The staged snapshot passed full validation before atomic replacement.
  The rollback copy was subsequently moved outside the project to
  ../pez_HL294-rollback-backup/candle-snapshot.before-gap-repair-20261007.json.gz
  during compression preparation; its original SHA-256 was verified.
- Ten historical adverse-result fixtures, their overlay generator and a stale
  chart probe tied to deleted staging metadata/obsolete minified identifiers were
  removed. Maintained regression tests remain. Staticcheck found no unused
  backend code; the frontend import review found no removable production module.
- A duplicate Chrome download, superseded large heap snapshots and a Finder
  cache file and test caches were removed, reclaiming **567 MiB in the workspace**.
  Another **28.9 MiB** of owned temporary audit tools were cleared. Prior baseline
  analysis, latest evidence and current Chrome were retained. The unused
  Lighthouse import was removed and its harness syntax/suites rechecked.

## Verification

- Focused compression negotiation, byte-for-byte round-trip and header tests pass.
- Focused scanner/chart tests: **51 passed**.
- Full frontend: **177 files / 1,639 tests passed**, rerun on the final label fix.
- Smoke harness: **12 passed**, rerun after tool cleanup.
- Full Go race suite: **647 top-level tests passed**, no reported races.
- Go vet, Staticcheck and **147 Python tests** passed.
- Saved snapshot: **918 series / 4,761,013 candles**, no structural errors;
  **66 gaps** remain. The acceptance run used the repaired snapshot hash.
- Recovery: **8 live gates passed**. Chart: **341 checks passed**.
- Scanner: **13 live checks passed**. Book: **16 live checks passed**.
- Initial rebuilt diagnostic: **all 16 gates passed**. The user ended the
  planned thirty-minute soak; **762.3 seconds / 77 baseline samples** were
  retained (about 12.7 minutes), with **7,978 baseline market frames**.
- DevTools multi-tab, 4× CPU/network slowdown, controlled socket outage and
  recovery, timeline, CPU profile, heap snapshots and accessibility capture
  passed with zero runtime/HTTP errors. p95 animation-frame gap: **17.6 ms**;
  30 observed long tasks, p95 **108 ms**, maximum **143 ms**.
- Post-GC shallow allocations: **39,730,458 → 39,904,333 bytes**
  (**+173,875 bytes / +0.44%**). This bounded comparison is not proof against leaks.
- Backend sampling across eleven minutes of the latter baseline/early recovery:
  average CPU **3.28% of one core**; RSS **0.81–1.97 GiB**; allocated Go heap
  **0.93–1.62 GiB**. Subscription count stayed **70**, with zero shedding.
- Initial rebuilt Lighthouse: **94 performance / 100 accessibility / 100
  best practices**. Candle responses totaled **4.08 MiB across 45 requests**,
  compared with **15.05 MiB across 44 requests** in the original navigation.
  These are separate live loads, not an exact identical-input benchmark.
- Final scanner-label follow-up: **all 9 live/Lighthouse/fingerprint gates passed**;
  recovery/chart/scanner/book checks again pass (**8 / 341 / 13 / 16**). All
  **41 qualified scanner sources** verify. Book receive-to-DOM p95 is
  **16.1 ms BTC / 16.2 ms NEAR**, with the saved 39-market watchlist.
- Final Lighthouse: **97 performance / 100 accessibility / 100 best practices**.
  The unscored `label-content-name-mismatch` audit also passes with **zero
  affected nodes**. Candle responses total **4.12 MiB across 45 requests**.
- The backend and all **185 tested backend fingerprints** match the full-race
  run. Final release/harness and changed-source hashes match their tested copies;
  the root snapshot and rollback copy match their recorded hashes. The final
  adjustment affects card naming only; performance profiles belong to the first
  repaired bundle. No second soak was run.

Raw initial and final diagnostic reports were removed during the subsequent
compression cleanup. Results above are the retained historical summary. The
original server shutdown was intentional, as confirmed by the user.

## History limits

All **66 remaining one-minute gaps** were individually requested from the
official exchange API; every request returned an empty array. They cannot be
repaired from that API at this time. Unavailable history is not replaced with
invented candles. The per-gap audit summary is preserved in the [compression cleanup record](COMPRESSION_CLEANUP_2026-10-08.md).
Hyperliquid documents availability of only the most recent 5,000 candles per
interval. [Official candle snapshot API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot).

This bounded observation does not establish overnight retention, actual
system sleep/wake or funded-order acceptance. The isolated runtime contains no
copied credentials or bot state.
