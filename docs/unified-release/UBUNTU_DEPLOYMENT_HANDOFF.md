# Ubuntu deployment handoff (for Codex)

Do not start before: the Track A frozen window has ended (2026-12-31T17:24:00.799Z), its verification report is finalized and reviewed, and
release authorization is given. The date alone does not authorize activation.

## Artifacts
- `deploy/releases/intelligence-dashboard-v2.json` (verify with `python3 -I deploy/release_manifest.py check --repo . --manifest ...`)
- `deploy/releases/route-inventory-v2.json`, `deploy/releases/intelligence-dashboard-v1.json` (do not activate v1)
- Tooling: `preflight-`, `build-`, `activate-`, `verify-`, `rollback-intelligence-dashboard.sh`, `activate-release.sh`, `release_manifest.py`.
- Do not overwrite `~/dashboard-stage-v2/6630600/` or the earlier `hyperliquid-server.next` / `web/dist.next`.

## Sequence
1. Read-only: `sh preflight-intelligence-dashboard.sh` (expect `SAFE_TO_BUILD`/`SAFE_TO_STAGE` before the window, `ACTIVATION_REQUIRES_REVIEW` inside it).
2. Build into a new version directory: `sh build-intelligence-dashboard.sh --release-id <rev> --source <git archive of the approved commit>`
   (or ship a Linux amd64 cross-compile with `SHA256SUMS`). It takes an exclusive lock and builds `hyperliquid-server` and `research-compat`.
3. Run `research-compat -dir ~/jev-lab/research/runtime/publish` from the release: must report PASS, 0 warnings.
4. Optional: upgrade the Decision Evaluation publisher from `research/ubuntu/decision-evaluation` so `lineage.json` is published (no dashboard restart needed).
5. `sh activate-intelligence-dashboard.sh --release-id <rev> --stage` records rollback data and refuses to overwrite a different staged release.
6. After authorization and inside the candle window: `--activate [--acknowledge-review]`. This swaps binary and `web/dist` as a pair, restarts
   `jev.service` once, checks health, readiness, 401 on research routes, new routes protected, dashboard served and the market stream, and restores the
   previous pair automatically on any failure.
7. `JEV_VERIFY_TOKEN=... sh verify-intelligence-dashboard.sh --release-id <rev>` (token from the environment only).

Never touched by any script: Track A, other engines, databases, timers, crontab, `/etc/jev/lan.env`, `~/private-dashboard/`, Tailscale.
Remote iPhone access is unchanged: same-origin relative API, `wss:` from https pages, bearer/`pez-token` auth, no token in any URL (covered by
`web/src/utils/__tests__/remote-access.test.js`).

## Environment variables the server reads (names only)
`PEZ_RESEARCH_DIR`, `PEZ_RESEARCH_REGISTRY_DIR`, `..._REHABILITATION_DIR`, `..._WEIGHTING_DIR`, `..._RISK_DIR`, `..._EXECUTION_DIR`, `..._REGIME_DIR`,
`..._FUSION_DIR`, `..._CAMPAIGN_DIR` and the leverage, decision-evaluation, replay, promotion and economics equivalents; the manifest lists each.
