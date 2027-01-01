# Architecture audit artifacts and reproduction

**Report cleanup (October 3–4 and October 8, 2026):** Generated `performance-results/` reports were removed, including the later October 4 smoke logs and CPU profile. October 8 also removed downloaded Chrome/Lighthouse tools for compression; future diagnostics restore them. The measurements below are historical summaries; named raw artifacts are no longer available in this workspace. Source tests and audit tools remain, and future runs may recreate the report folder. Production persistence in `data/` was retained. Use `make clean-reports` after reviewing future output, or `make clean-generated-data` to also clear backtest downloads and test caches. See the [saved-data cleanup record](../../docs/SAVED_DATA_CLEANUP_2026-10-04.md).

The obsolete adverse-result fixtures and their overlay generator were removed during the October 7 repair cleanup. Their corrected behaviors are covered by maintained regression suites. The remaining scripts provide inventory, SDK parity, specialized browser probes and bounded soak observations. The supported release diagnostic is `bash scripts/live_smoke.sh diagnostic`.

Run from the repository root. Results are saved under `performance-results/architecture-audit-2026-09-28`. The original production server and persistence must stay separate from the isolated instance. Never copy keys into that instance.

- `inventory.py`: inventory and source fingerprints. Preserve the original inventory before using it to compare a later release.
- `sdk_parity.py`: compares saved Go action signatures with frozen official SDK signing functions. The artifact records the source hash and public test key. This is entirely local computation.
- `browser_probe.mjs`: isolated browser policy/worker probe.
- `soak.mjs`: actual 4h20 browser/server observation, 30-second samples and 15-minute symbol/timeframe changes. Requires an isolated loopback server and browser CDP endpoint. Example: `env PEZ_URL=http://127.0.0.1:5002 PEZ_CDP_URL=http://127.0.0.1:9224 node scripts/architecture_audit/soak.mjs`. It rejects port 5001. It does not establish funded execution correctness.
- `summarize_soak.py --write`: analyzes saved samples, including raw readiness strings, selection ownership, forming-bar exclusion, and UTC midnight boundary observations. It can run while the soak continues; a checkpoint summary is not a completed result.

The old `chart_rejection_probe.mjs` was removed: it depended on deleted staging metadata and hard-coded minified identifiers from an obsolete bundle. Maintained chart/recovery smoke now checks current runtime telemetry.

`isolation.json` described the original staged run. That staging directory is temporary and need not remain on disk after cleanup. Historical fingerprint/lock artifacts and raw results were removed; Markdown records remain. A future reproduction should create its own stage/profile/output directory and use intended production settings for release acceptance. The original audit deliberately used a reduced hydration budget; do not silently treat its availability measurements as normal production behavior.

The original UI harness's cumulative rejected-update check can flag legitimate ownership guards. The original desktop geometry also reverted to a tiny native headless viewport after mobile emulation, hiding the chart. Both limitations are retained in the report, with the visible repeat saved separately. Do not overwrite original evidence with later repaired runs.

Post-repair helpers support separate output paths: `PEZ_AUDIT_REPORT_DIR` for inventory/soak, `PEZ_AUDIT_PROBE_REPORT` for the browser probe, and a second positional output directory for SDK parity. The strict UI stress harness and its historical staged wrappers were retired on October 5 at the operator's request. Use `bash scripts/live_smoke.sh` for maintained frontend/backend/chart/scanner/recovery checks; practical UI and long-soak verification are manual. A bounded rollover observation may use `PEZ_AUDIT_SOAK_MS`, `PEZ_AUDIT_FIXED_TIMEFRAME=4h`, and `summarize_soak.py --report-dir <new-directory> --boundary <UTC-ISO-time> --write`. Keep original result files intact.

After report cleanup, generate new inventory/output files before invoking dependent tools. The removed adverse-result overlays are no longer part of the supported workflow. The removed reports are not reproducible solely from their old paths. Normal app startup, builds, and test suites do not require this output folder.

The October 5 recovery repairs use ordinary regression tests and the focused
`bash scripts/live_smoke.sh recovery` release suite. That suite covers request
ordering, socket ownership, retry exhaustion, live/history races and reconnect
reconciliation; it does not reinstate the retired UI stress/performance harness.
The obsolete `scripts/edgecase_audit` adverse-result fixtures were removed after
conversion to normal tests. See [repair verification](../../docs/RECOVERY_REPAIR_2026-10-05.md).

## October 12 wiring computation probes

`node scripts/architecture_audit/wiring_efficiency.mjs [source-root]` measures
unchanged/changing-candle scanner computation and forming-tail candle merges,
with output hashes and raw warm samples. Run alternating baseline/current pairs
without concurrent tests/builds; these are synthetic computation timings.

`node scripts/architecture_audit/scanner_incremental_parity.mjs <baseline-source-root>`
compares complete scanner opportunity objects across 320 sequential evaluations
covering revisions, irregular sources, calendar transitions and eligibility.
The baseline needs its complete relative ES-module dependencies and
`web/package.json` declaring `"type": "module"`. Preserve baseline hashes and
review patches before deleting scratch sources. See the
[follow-up report](../../docs/WIRING_EFFICIENCY_FOLLOWUP_2026-10-12.md) for results.

`node scripts/architecture_audit/market_fanout_probe.mjs` passively compares
shared event IDs/payloads on two market sockets against an isolated server
(`PEZ_URL=http://127.0.0.1:5002`); it rejects the normal operator port.
