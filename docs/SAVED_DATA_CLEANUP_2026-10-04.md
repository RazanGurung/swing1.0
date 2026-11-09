# Saved-data cleanup — October 4, 2026

Removed approximately **13.0 MB from the project tree** without changing live
scanner behavior or candle persistence. The live scanner does not save scores,
signals, or observation history; its current results and bounded diagnostics
remain in memory. Observation journaling was retired September 30.

| Cleanup | Result |
|---|---|
| Historical backtest downloads | 10 JSON files, 3,387,230 bytes, moved out of `scripts/scanner_validation/data/` |
| Generated reports and caches | 106 files, 9,649,730 bytes, deleted by `make clean-generated-data` |
| Total removed from project | 13,036,960 bytes; approximately 13.0 MB |

The backtest downloads remain temporarily recoverable from
`/private/tmp/pez-HL291-scanner-cache-gx8t64vm/data/`. That move reduced project
size without reclaiming their disk space. The second cleanup deleted
`performance-results/`, `scripts/cvd_validation/reports/`, Vitest's `.vite`
cache, and root `.DS_Store`. These held smoke-test logs, scanner samples,
benchmark reports, CVD CSVs, and a CPU profile. Documented results, including
failed benchmark limits, remain historical summaries; the deleted raw output
requires a fresh validation run to recreate.

The shared `data/candle-snapshot.json.gz` remains for faster cold starts and
to avoid downloading chart/scanner history again. Each save replaces the
snapshot rather than appending observations. Idle series expire after seven
days, and snapshot saves omit expired series. The inspected snapshot contained
935 series; none had an idle stamp older than seven days.

Saved color templates, watchlist hints, market extremes, credentials, and the
trade execution journal remain. Source tests, fixtures, Markdown summaries,
`web/dist`, the server binary, vendored dependencies, and installed packages
also remain; only the generated `.vite` cache inside `node_modules` was removed.

## Verification and future cleanup

All **66 Python scanner/backtest unit and parity tests passed** after the
backtest downloads were moved. The generated-data cleanup confirmed unchanged
SHA-256 hashes for **1,381 release files** and unchanged file identities, sizes,
and modification times for production files in `data/`. No application code
changed, so this cleanup did not rebuild or restart the application.

Run these commands from the project root after reviewing any test output:

| Command | Removes |
|---|---|
| `make clean-scanner-cache` | Backtest downloads and scanner Python bytecode cache |
| `make clean-reports` | Raw performance/smoke and CVD reports |
| `make clean-generated-data` | Both groups above, Vitest caches, and root `.DS_Store` |

These are explicit cleanup commands. Backtest downloads are created only when
the historical simulator is invoked; ordinary scanner operation and its
unit/parity tests do not write that cache. Future test runs may create new
reports. The next backtest downloads its candles again and may produce different
results because the historical market window has advanced.

## October 5 completion

[Smoke completion](SMOKE_COMPLETION_2026-10-05.md) closes the follow-up after
operator verification on port 5001. Removed 45.94 MB of generated
reports, caches and temporary diagnostics, plus six retired UI stress harness
files and their command wiring. Maintained backend/chart/scanner checks pass.
Production persistence, release artifacts and dependencies remain.
