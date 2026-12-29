# Consolidated Intelligence Dashboard: handoff for Codex

**Nothing in this release has been deployed.** It was developed and tested locally (Windows plus a WSL Ubuntu 22.04 shell for the deploy-script rehearsal). Ubuntu was not touched.

## A. Release identity

- Branch `release/jev-intelligence-dashboard-v1`; release commit = the tip of that branch (a manifest cannot contain its own commit id; use `git rev-parse origin/release/jev-intelligence-dashboard-v1` once pushed).
- The release now contains **all five intelligence engines**. Ancestry: master `e25fdc9` → `recovery/ubuntu-research-lab` `386275e` → rehabilitation `ba8d076` → weighting `5e0f052` → risk `1de05ec` → entry/exit `90c722c` → merge of the earlier three-engine dashboard release `81c207f` (`b5a7302`) → Market Regime Intelligence. Each branch already contains its predecessors; the only content merge was `81c207f` (two conflicts, `cmd/server/main.go` and `web/dist/index.html*`, resolved by keeping both sides and rebuilding).
- Included: Research Lab and analytical registry recovery, Model Rehabilitation, Dynamic Model Weighting, Risk/Leverage/Capital, Entry & Exit Intelligence (with the canonical position simulator and foundational attribution), Market Regime Intelligence, and the Intelligence Engines overview covering all five.
- A full Trade Decision Attribution engine does not exist and is shown nowhere.
- Machine-readable identity: `deploy/releases/intelligence-dashboard-v1.json`.

## B. Inventory

- Backend: `internal/research/{consistency,diagnostics,inventory,execution,regime}.go`, `cmd/server/main.go` (startup diagnostics, never blocks start), `route_inventory_test.go`, `deploy/releases/route-inventory-v2.json`, `internal/middleware/api-route-policy.json`.
- Routes: **110** research routes, all `GET`, all behind authentication: rehabilitation 8, weighting 17, risk 12, execution 16, regime 16, **fusion 16**, analytical registry 7, research lab 18. (The five-engine release `85defb3` had 94; the Fusion routes are the only addition.)
- Frontend: pages for every engine (`pages-rehab/weighting/risk/execution/regime.js`), the five-engine overview `pages-intelligence.js`, `engine-health.js`, shadow-only banner on every experimental page, `degraded` state in `ui-kit.js`, rebuilt `web/dist` (older hashed assets are kept so open tabs and rollback keep working).
- Deploy tooling (`deploy/`): preflight, build, activate (stage/activate), verify, rollback, shared library, rehearsal test, `intelligence-dashboard.env.example`. The engines' own installers (`install-*.sh`) are separate and **not** run by this release.
- Reporting directories (under `/home/rajan/jev-lab/research/runtime/`): `rehabilitation`, `weighting`, `risk-intelligence`, `execution-intelligence`, `regime`. Defaults need no configuration on the current layout.

## C. Compatibility

- The dashboard is read-only: no write route, no research trigger, no training, no inference, no settlement.
- Authentication unchanged; a Go test asserts 401/403 for every research route without a token.
- Track A: no protected file, prompt, database or verification record is read or written by any script. Scripts never read `/etc/jev/lan.env`, never rewrite the crontab, never `daemon-reload`, create no `jev-*` unit.
- Engines are not reinstalled or restarted. A snapshot published mid-run says `RUNNING`; the dashboard treats a RUNNING status older than 600 s as stale and never as "running now". Publishers were not changed.
- Future engines: `docs/INTELLIGENCE_FEATURE_REGISTRATION.md`.

## D. Testing (local)

| Check | Result |
|---|---|
| Frontend, full suite | 220 files, 2280 tests pass |
| Go `internal/research`, `handlers/http`, `middleware`, `config`, `cmd/server` | pass (110-route inventory, token policy, read-only routes) |
| `go build ./...`, `go vet` on the changed packages | pass |
| Deploy rehearsal (`sh deploy/test-intelligence-dashboard.sh`, Ubuntu 22.04 on WSL, five reporting directories) | 24 checks pass |
| Market Regime engine (Python) | 66 pass; plus 19 end-to-end consumer tests (`python -B test.py --e2e`) |
| Rehabilitation suite | 76 pass |
| Browser (Chrome, isolated mock API, synthetic fixtures) | regime pages render; earlier three-engine pages verified in the previous release |

Not run: Go `-race` (no C compiler on the build host; run `go test -race ./internal/research/...` on Linux). The six `TestProfile*` tests in `internal/handlers/websocket` fail on the unmodified base too (Windows directory-fsync); not related. Screenshots use synthetic fixtures; the authenticated live dashboard has not been seen.

## E. Ubuntu deployment (for Codex)

Rules: nothing here runs sudo itself except the existing registry activation step. Run only after review.

1. Stage the approved revision as an export (not `git reset` on the Ubuntu tree, which may be dirty).
2. `sh deploy/preflight-intelligence-dashboard.sh --release-id <ID>` → read-only. Results: `SAFE_TO_STAGE`, `SAFE_TO_BUILD`, `SAFE_TO_ACTIVATE`, `ACTIVATION_REQUIRES_REVIEW` (exit 2), `ACTIVATION_BLOCKED` (exit 3).
3. `sh deploy/build-intelligence-dashboard.sh --release-id <ID> --source <export dir>` → verifies frontend assets against the manifest, builds the Linux binary at low priority (`nice 19`, `GOMAXPROCS=2`, behind `~/jev-capacity/guard heavy` when present).
4. `sh deploy/activate-intelligence-dashboard.sh --release-id <ID> --stage` → records rollback data, stages `hyperliquid-server.next` and `web/dist.next`; running service unchanged.
5. `sh deploy/activate-intelligence-dashboard.sh --release-id <ID> --activate` (needs sudo; adds `--acknowledge-review` only after a person reviewed `ACTIVATION_REQUIRES_REVIEW`). It reuses `activate-analytical-registry.sh`, so the pending registry activation is performed by this same step.
6. `JEV_VERIFY_TOKEN=... sh deploy/verify-intelligence-dashboard.sh --release-id <ID>` → read-only; without a token the authenticated checks report DEGRADED, not passed.
7. Rollback: `sh deploy/rollback-intelligence-dashboard.sh --release-id <ID> [--restart]`. It restores the previous binary and `web/dist`; it never touches research data. `--restart` only inside the candle window.

Interruption: one `jev.service` restart (seconds). The new Go routes only exist after that restart; a `web/dist` swap alone needs none but would call routes the old binary lacks.

**Track A timing.** The observation window runs until 2026-12-31T17:24:00Z. Activation inside it is classified `ACTIVATION_REQUIRES_REVIEW`. Restart `jev.service` only from +35 min to −10 min of a 4h candle close. If that cannot be shown to be safe, **wait until after the window**; staging and building are safe at any time. Required headroom: 3 GB disk, about 1.2 GB memory for the build, load below 75 % of CPUs.

## F. Known limitations

- No prospective evidence is invented: engines with little evidence show "insufficient evidence".
- The Research Lab keeps its page in memory: no URL per page and no browser back/forward inside the lab (unchanged behaviour).
- Counts shown come from snapshots; if a publisher omits a field, the page says "not published".
- Binary digest cannot exist before the Linux build; `build-manifest.json` records it and preflight checks it.
- Unverified assumptions: behaviour under real systemd, Landlock and the live sudo policy; the live authenticated dashboard.
