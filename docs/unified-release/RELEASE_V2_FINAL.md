# Unified Intelligence Dashboard V2 — final release record

Branch `release/jev-unified-intelligence-v2`, continuing from the pushed commit `6630600`. **Local only.** Nothing here was pushed, merged,
deployed or run against Ubuntu; Ubuntu was only inspected read-only through `rajanai`.

## The three compatibility issues from the Codex staging audit

| # | Issue | Result |
|---|---|---|
| 1 | Manifest warnings (63 on Ubuntu): the reader only understood the envelope manifest | **Resolved in code.** `internal/research/manifest.go` reads both shapes (envelope `data.files` as list / digest map / digest+bytes map, and the legacy top-level `files` + `snapshot_id` used by leverage-intelligence and decision-evaluation). Run against a read-only copy of the real Ubuntu publications: 142 sections checked, 141 available, 0 invalid, 0 mixed-generation, **0 reader warnings** (was 63). |
| 2 | Decision Evaluation `lineage.json` missing | **Resolved in the source, awaiting a publisher upgrade on Ubuntu.** The deployed release `0.1.0-e6d0820d1057-diag2` has no `lineage.py`; this branch publishes it, including an explicit-identifier 15-stage chain per correction. Until it is deployed the page shows an upgrade-pending state, not zeros. `promotion/lineage.json` is never substituted. |
| 3 | Zero defaults and campaign display | **Resolved.** Unknown counts stay unavailable (never 0), failed/deferred shown separately, Brier paired comparison weighted by matched counts, no profitability claim, no invented ETA. |

## Commits after 6630600 (oldest first)

`0d516a3` manifest compatibility · `9fde666` economics-lab reconciled with the deployed 9769c56-observe2 · `756de25` campaign and economics-evidence dashboard ·
`b1f4427` lineage chain (engine) · `dc51e9b` lineage dashboard · `af416d4` route inventory v2 · `50d603b` release compatibility checker ·
`c0e2357` removal of an accidentally committed `web/src/node_modules` · `fa51e66` remote-access tests · `734c2ba` V2 deployment tooling and manifest ·
`0b88bb0` route-contract test pointed at inventory v2.

## Test results (final tree)

| Suite | Result |
|---|---|
| Frontend (vitest) | 235 files, 2,470 tests; the one failing file was my own stale path to the renamed route inventory, fixed in `0b88bb0` (re-run: 4/4) |
| Production build | clean and reproducible: rebuilding changes no tracked file |
| Go `cmd/server internal/research internal/middleware internal/config` | pass |
| Go `./...` | 4 packages fail, all in code this release does not touch (`git diff 6630600 HEAD` on those paths is empty); see KNOWN_LIMITATIONS.md |
| Linux amd64 cross-compile (`CGO_ENABLED=0`) of `cmd/server` and `cmd/research-compat` | builds |
| Python: decision-evaluation 53, economics 33, fusion 143, promotion 50 | pass |
| `research-compat` on the real Ubuntu publications (read-only copy) | PASS |
| Deployment rehearsal (`deploy/test-intelligence-dashboard.sh`, WSL, throw-away directory) | 35/35 |
| Browser, desktop 1500px and iPhone 390px, 16 pages | no overflow, no `undefined`/`NaN`/`[object Object]`, 0 misaligned columns; screenshots in `screenshots/` |

The browser run uses a local stub that serves committed engine fixtures, so it proves rendering and layout, not live Ubuntu data.

## Readiness

| Item | Classification |
|---|---|
| Release as a whole | `READY_FOR_STAGING`; `READY_FOR_ACTIVATION_AFTER_TRACK_A_REVIEW` |
| Decision Evaluation lineage | `READY_WITH_OPTIONAL_PUBLICATIONS_UNAVAILABLE` until the publisher is upgraded |
| Historical campaign exporter publications | `READY_WITH_OPTIONAL_PUBLICATIONS_UNAVAILABLE` for the optional extra fields listed in KNOWN_LIMITATIONS.md |
| Go test failures on Windows | not a deployment blocker (Windows-only behaviour, untouched code) |

Not declared simply `READY`: the build compiles and every local check passes, but the activation gate also needs the Track A verification report to be
finalized and reviewed after 2026-12-31T17:24Z, and the live Ubuntu run of `preflight` and `research-compat` has not been done by me.

## Documents
`COMPATIBILITY_REPORT.md`, `UBUNTU_DEPLOYMENT_HANDOFF.md`, `ROLLBACK.md`, `KNOWN_LIMITATIONS.md`, `screenshots/` (16 pages, desktop and mobile).
