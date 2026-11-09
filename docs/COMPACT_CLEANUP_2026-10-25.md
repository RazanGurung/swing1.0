# Compression cleanup — October 25, 2026

The operator and all project test/debug listeners are stopped. The current
frontend, signed server executable, offline dependencies and saved data remain
ready to run. A separate `pez_HL318-clean-20261025.zip` on the Desktop omits
first-party regression test files and their test-only fixtures/configuration;
the working project retains its maintained tests.

Removed three uncalled, unexported Go helpers after call-graph analysis and
repository-wide reference checks: `loadCVDScanCandles`, `rollingTimeMean`, and
`decodeSnapshotSeries`. Snapshot version compatibility remains implemented in
the active streaming decoder. The repeat Go analysis, including test entry
points, reports no unreachable functions. All 450 scanned frontend/script
modules were reviewed for import reachability; no unreferenced frontend module
was found. None of the 329 maintained test files were exact duplicates.

Pruned **24 obsolete frontend bundles / 941,927 bytes**. The current import
graph retains **42 assets**, with zero obsolete outputs remaining. All **84**
Brotli/gzip variants decode exactly. Removed project caches, Python bytecode,
Finder metadata, stale process state, temporary test storage and the preceding
review's disposable scratch reports. Clearing the Go build/test cache removed
approximately **1.82 GB** of cached files outside the project.

The two affected packages passed **263 race test/subtest results**, including
**194 top-level tests**. Go vet and the signed server rebuild passed. Frontend
runtime code is unchanged by this cleanup; the preceding 1,947-test frontend
and live acceptance remain their dated verification. No server was restarted
for this cleanup. All **104 saved-data files** match their post-shutdown hashes.

The ZIP preserves source, launchers, build dependencies, licenses, the current
release and saved application data. Third-party packages remain intact. Local
regression tests remain available in the original folder. The archive's CRCs,
manifest and file hashes are checked after creation. The earlier review's
compact evidence remains in `CHART_RUNTIME_REVIEW_2026-10-25.json`; raw paths
listed in that historical report were removed during this cleanup.

[Compact evidence](COMPACT_CLEANUP_2026-10-25.json) records the cleanup counts,
validation and archive policy. Raw cleanup logs are temporary diagnostic output.
