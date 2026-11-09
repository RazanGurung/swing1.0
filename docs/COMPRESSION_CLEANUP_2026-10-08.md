# Compression cleanup — October 8, 2026

The current project folder is `pez_HL294`. Generated test reports, profiles,
heap snapshots, downloaded Chrome for Testing/Lighthouse tooling, CVD reports,
and disposable caches were removed at the user's request before compression.
Application source, maintained test source, lockfiles, build scripts, vendored
Go dependencies, application npm dependencies, frontend release assets and all
production persistence (including the candle rollback backup) were retained.
No rebuild or test execution was needed for this generated-file cleanup.

| Removed | File bytes (MiB) | Files |
|---|---:|---:|
| `performance-results` | 248.18 | 156 |
| `.tools` | 492.20 | 13,599 |
| `scripts/cvd_validation/reports` | 0.30 | 3 |
| `.DS_Store` | 0.01 | 1 |

The folder now occupies approximately **340.2 MiB on disk**.

Removed **740.69 MiB of file contents** across **13,759 files**.
SHA-256 comparison verified **6,878 retained files** unchanged; documentation
updates are intentionally excluded from that preservation check. Symlink
contents were not followed. The server executable was already absent before
this cleanup; it was not removed by this operation.

The prior completed results remain historical summaries in
[dashboard repair](DASHBOARD_REPAIR_2026-10-07.md) and
[dashboard diagnostic](DASHBOARD_DIAGNOSTIC_2026-10-07.md): 1,639 frontend tests,
647 Go race top-level tests, 147 Python tests, 12 harness tests; 16 initial
diagnostic gates and 9 final live/Lighthouse/fingerprint gates passed.
Final Lighthouse: 97 performance / 100 accessibility / 100 best practices,
including a passing visible-label audit. Raw reports and their individual
fingerprint records are no longer included in this compressed-folder preparation.

Future runs recreate reports. `bash scripts/live_smoke.sh diagnostic` also
re-downloads and verifies the then-current Stable Chrome and installs Lighthouse;
ordinary application build/runtime dependencies remain present.

## Follow-up: repair backup moved outside the project

The repair created an **85.23 MiB** rollback snapshot. This was additional
space introduced by the edit, rather than test code. It has now been moved to
`../pez_HL294-rollback-backup/candle-snapshot.before-gap-repair-20261007.json.gz`
(relative to the project root), with its SHA-256 verified unchanged. The active
candle history remains inside `data/` and its SHA-256 is also unchanged.

The project now occupies approximately **254.9 MiB on disk**. The earlier
340.2 MiB measurement above describes the generated-report cleanup stage.
The active history was already 85.23 MiB before the repair and is now 86.49 MiB;
the repair itself increased that file by about 1.25 MiB. Without the prior
folder/archive, the user's earlier roughly 100 MB measurement cannot be
reconciled as an exact uncompressed-folder comparison.

A full project ZIP, `pez_HL294-full-20261008.zip`, is created beside the project with source,
maintained tests, docs, dependencies, current frontend output and active saved
history. The separate rollback backup is kept outside that ZIP. ZIP contents,
checksums and original files are verified during creation. This ZIP is a local
project archive; preserve it privately if the folder contains account state.

## Preserved historical-gap summary

The repaired snapshot contains 918 series / 4,761,013 candles. Added 2,527
authoritative candles across two gaps; all 66 remaining old one-minute gaps
returned empty arrays from the official exchange API. The table below preserves
the completed audit's locations after its generated JSON report was removed.

| Coin | Interval | Missing range start (UTC) | Next retained candle (UTC) | Missing buckets | Audit result |
|---|---|---|---|---:|---|
| xyz:JPY | 1m | 2026-08-10 02:02 | 2026-09-07 02:23 | 40,341 | exchange-returned-no-history |
| CASHCAT | 1m | 2026-08-13 03:21 | 2026-08-23 11:52 | 14,911 | exchange-returned-no-history |
| CASHCAT | 1m | 2026-08-26 23:13 | 2026-08-28 16:57 | 2,504 | exchange-returned-no-history |
| XMR | 1m | 2026-08-13 03:23 | 2026-08-19 06:44 | 8,841 | exchange-returned-no-history |
| BTC | 1m | 2026-09-12 21:44 | 2026-09-17 12:23 | 6,639 | exchange-returned-no-history |
| BTC | 1m | 2026-09-27 22:06 | 2026-09-28 07:21 | 555 | exchange-returned-no-history |
| ENA | 15m | 2026-09-01 03:45 | 2026-09-26 10:00 | 2,425 | authoritative-backfill |
| VVV | 1m | 2026-08-23 03:45 | 2026-09-05 16:32 | 19,487 | exchange-returned-no-history |
| xyz:ZHIPU | 1m | 2026-08-10 04:10 | 2026-08-14 06:38 | 5,908 | exchange-returned-no-history |
| xyz:ZHIPU | 1m | 2026-08-17 19:47 | 2026-08-23 12:57 | 8,230 | exchange-returned-no-history |
| ZRO | 1m | 2026-09-20 22:32 | 2026-09-28 05:12 | 10,480 | exchange-returned-no-history |
| LIT | 1m | 2026-08-12 21:13 | 2026-08-20 10:12 | 10,859 | exchange-returned-no-history |
| LIT | 1m | 2026-08-26 23:15 | 2026-08-30 07:37 | 4,822 | exchange-returned-no-history |
| LIT | 1m | 2026-09-02 19:26 | 2026-09-07 02:23 | 6,177 | exchange-returned-no-history |
| xyz:CXMT | 1m | 2026-08-10 02:17 | 2026-08-14 03:01 | 5,804 | exchange-returned-no-history |
| HYPE | 1m | 2026-08-11 19:45 | 2026-08-19 08:08 | 10,823 | exchange-returned-no-history |
| xyz:MU | 1m | 2026-08-10 02:06 | 2026-09-06 14:08 | 39,602 | exchange-returned-no-history |
| ENA | 1m | 2026-08-11 13:38 | 2026-08-12 11:56 | 1,338 | exchange-returned-no-history |
| ENA | 1m | 2026-08-16 02:15 | 2026-08-18 03:02 | 2,927 | exchange-returned-no-history |
| xyz:CL | 1m | 2026-08-12 16:26 | 2026-08-20 10:25 | 11,159 | exchange-returned-no-history |
| xyz:CL | 1m | 2026-08-26 20:35 | 2026-08-27 10:51 | 856 | exchange-returned-no-history |
| xyz:CL | 1m | 2026-08-30 22:12 | 2026-09-06 02:51 | 8,919 | exchange-returned-no-history |
| xyz:CL | 1m | 2026-09-11 14:57 | 2026-09-17 09:33 | 8,316 | exchange-returned-no-history |
| xyz:CL | 1m | 2026-09-23 00:43 | 2026-10-03 11:46 | 15,063 | exchange-returned-no-history |
| xyz:NVDA | 1m | 2026-08-10 02:05 | 2026-08-23 07:51 | 19,066 | exchange-returned-no-history |
| xyz:SNDK | 1m | 2026-08-10 02:19 | 2026-08-13 23:38 | 5,599 | exchange-returned-no-history |
| xyz:CRCL | 1m | 2026-08-10 02:22 | 2026-08-16 11:21 | 9,179 | exchange-returned-no-history |
| SUI | 1m | 2026-08-10 13:40 | 2026-08-15 03:26 | 6,586 | exchange-returned-no-history |
| xyz:XYZ100 | 1m | 2026-08-10 02:03 | 2026-08-14 06:59 | 6,056 | exchange-returned-no-history |
| xyz:XYZ100 | 1m | 2026-08-17 20:09 | 2026-10-03 14:35 | 67,346 | exchange-returned-no-history |
| ADA | 1m | 2026-08-10 02:20 | 2026-08-15 17:20 | 8,100 | exchange-returned-no-history |
| xyz:EWY | 1m | 2026-08-10 02:24 | 2026-08-14 12:50 | 6,386 | exchange-returned-no-history |
| NEAR | 1m | 2026-08-10 02:19 | 2026-09-06 16:34 | 39,735 | exchange-returned-no-history |
| NEAR | 1m | 2026-09-10 03:55 | 2026-10-04 17:21 | 35,366 | exchange-returned-no-history |
| PUMP | 1m | 2026-08-10 02:15 | 2026-08-12 07:05 | 3,170 | exchange-returned-no-history |
| PUMP | 1m | 2026-08-15 22:24 | 2026-08-19 05:47 | 4,763 | exchange-returned-no-history |
| AAVE | 1m | 2026-08-10 02:17 | 2026-08-20 10:24 | 14,887 | exchange-returned-no-history |
| ZEC | 1m | 2026-08-10 02:22 | 2026-08-14 07:33 | 6,071 | exchange-returned-no-history |
| ZEC | 1m | 2026-08-17 20:11 | 2026-08-18 10:37 | 866 | exchange-returned-no-history |
| ZEC | 1m | 2026-08-26 23:14 | 2026-08-27 10:08 | 654 | exchange-returned-no-history |
| TAO | 1m | 2026-08-10 02:22 | 2026-08-15 11:26 | 7,744 | exchange-returned-no-history |
| ETH | 15m | 2026-09-26 00:00 | 2026-09-27 01:30 | 102 | authoritative-backfill |
| xyz:SMSN | 1m | 2026-08-10 02:20 | 2026-08-14 08:20 | 6,120 | exchange-returned-no-history |
| ETH | 1m | 2026-08-10 02:01 | 2026-08-16 10:41 | 9,160 | exchange-returned-no-history |
| ETH | 1m | 2026-08-24 00:04 | 2026-09-03 10:03 | 14,999 | exchange-returned-no-history |
| ETH | 1m | 2026-09-06 21:59 | 2026-09-08 01:30 | 1,651 | exchange-returned-no-history |
| ETH | 1m | 2026-09-12 21:45 | 2026-09-22 07:51 | 13,566 | exchange-returned-no-history |
| xyz:SKHY | 1m | 2026-08-10 02:18 | 2026-08-14 02:56 | 5,798 | exchange-returned-no-history |
| xyz:SKHY | 1m | 2026-08-17 17:58 | 2026-08-19 13:38 | 2,620 | exchange-returned-no-history |
| xyz:GOLD | 1m | 2026-08-12 20:15 | 2026-08-20 01:35 | 10,400 | exchange-returned-no-history |
| xyz:GOLD | 1m | 2026-08-26 04:51 | 2026-09-22 07:55 | 39,064 | exchange-returned-no-history |
| xyz:SKHX | 1m | 2026-08-13 02:19 | 2026-08-13 15:54 | 815 | exchange-returned-no-history |
| xyz:SKHX | 1m | 2026-08-18 00:08 | 2026-08-21 13:42 | 5,134 | exchange-returned-no-history |
| xyz:ORCL | 1m | 2026-08-10 02:18 | 2026-08-14 03:25 | 5,827 | exchange-returned-no-history |
| xyz:ORCL | 1m | 2026-08-17 15:27 | 2026-08-23 06:19 | 8,092 | exchange-returned-no-history |
| xyz:KR200 | 1m | 2026-08-10 04:11 | 2026-08-14 08:39 | 6,028 | exchange-returned-no-history |
| xyz:KR200 | 1m | 2026-08-17 20:46 | 2026-08-20 10:56 | 3,730 | exchange-returned-no-history |
| WLD | 1m | 2026-08-10 13:40 | 2026-08-14 04:13 | 5,193 | exchange-returned-no-history |
| SOL | 1m | 2026-08-10 02:02 | 2026-09-08 01:40 | 41,738 | exchange-returned-no-history |
| xyz:AAPL | 1m | 2026-08-10 02:06 | 2026-08-19 14:02 | 13,676 | exchange-returned-no-history |
| xyz:AAPL | 1m | 2026-08-23 03:44 | 2026-08-23 08:41 | 297 | exchange-returned-no-history |
| FARTCOIN | 1m | 2026-08-11 19:46 | 2026-08-18 16:35 | 9,889 | exchange-returned-no-history |
| xyz:SP500 | 1m | 2026-08-17 19:34 | 2026-08-20 07:25 | 3,591 | exchange-returned-no-history |
| xyz:SP500 | 1m | 2026-08-24 20:18 | 2026-09-06 23:34 | 18,916 | exchange-returned-no-history |
| xyz:SP500 | 1m | 2026-09-10 14:01 | 2026-10-03 16:38 | 33,277 | exchange-returned-no-history |
| xyz:SILVER | 1m | 2026-08-10 02:04 | 2026-09-06 14:34 | 39,630 | exchange-returned-no-history |
| xyz:SILVER | 1m | 2026-09-10 03:14 | 2026-09-28 08:21 | 26,227 | exchange-returned-no-history |
| LINK | 1m | 2026-08-10 02:20 | 2026-08-12 03:49 | 2,969 | exchange-returned-no-history |
