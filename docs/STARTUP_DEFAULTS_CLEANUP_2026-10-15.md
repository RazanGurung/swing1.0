# Startup defaults and cleanup — October 15, 2026

Whale markers now start **off** and remain available through Indicators.
Movers starts **expanded**, including when an older session saved a collapsed
preference. Initial HTML, checkbox state and the Movers button match these
defaults before application initialization completes.

The preceding layout change is retained: scanner left, DOM right, matched
responsive widths, and OPPS / FEEDS / NEWS tabs without a pair-count badge.
News uses its existing live source and rendering path inside the scanner.

## Verification

- All **1,874 frontend tests across 194 files** pass.
- Production frontend rebuilt: `main-MFUBWUYO.js`, `styles-QTXWTW43.css`.
- An isolated browser verifies markers disabled, Movers expanded, and **36
  gainers plus 36 losers** populated in the visible header. Tab switching,
  scanner/trade visibility permutations, matched desktop/tablet rail widths
  and mobile News navigation pass without page exceptions.
- All **84 compressed variants** decode correctly; the retained current
  release contains 126 raw/compressed files. Final pruning finds no old assets.

## Cleanup

- Removed **88 obsolete hashed build files / 3,287,212 bytes** using the current
  release import graph. Refresh existing tabs after this explicit pruning.
- Removed disposable Vitest caches, local-storage fixtures, Finder metadata
  and generated report/backtest/bytecode caches where present.
- Removed prior tasks' temporary source/dependency copies, downloaded module
  archives, Go compilation cache, browser-probe fixtures, logs and screenshots.
  Pre-deletion measurement: **29,521 files / 1,854,251,337 bytes** in 58 temporary
  paths outside the project. This is separate from the build savings above.
- Reviewed **318 maintained test files**, with zero exact duplicate groups.
  Current regression tests remain; age alone does not make them obsolete.

All **705 checked source/support fingerprints** remain unchanged across cleanup,
and all **58 durable saved-data files** present at the preservation checkpoint
remain present. The first check also captured an in-progress candle-snapshot
temporary filename; the running server completed its normal atomic rename.
Cleanup does not target `data/` or pending snapshot files.

The backend executable, dependencies, saved history, profiles and operator
process are preserved. PID 77528 on port 5001 remains healthy/ready with a
connected Hyperliquid socket and 281/281 liquidation topics, zero rejected.
No backend change or restart is needed. Refresh the browser to load the new
startup defaults and current release graph.

[Compact evidence](STARTUP_DEFAULTS_CLEANUP_EVIDENCE_2026-10-15.json) retains the
verification, release hashes, removal totals and preservation results. Earlier
[runtime review evidence](RUNTIME_REVIEW_EVIDENCE_2026-10-15.json) remains intact;
its raw temporary output has now been removed. The full Go race/public-feed
acceptance in that review is historical and was not rerun for these defaults.
