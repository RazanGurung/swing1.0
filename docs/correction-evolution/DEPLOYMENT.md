# Deployment (Codex)

Nothing here has been deployed. Engines and the web application deploy independently: the engines work without the dashboard.

## Order
1. Confirm Track A is untouched and its window is respected. No `daemon-reload` before 2026-12-31T17:24Z.
2. Diff the deployed `current` releases of `execution-lab`, `leverage-lab`, `fusion-lab`, `decision-evaluation`, `rehabilitation-lab` against this branch (see COMPATIBILITY_REPORT). `execution-lab` and `leverage-lab` must include the as-of quote patch.
3. Install Rehabilitation, Fusion, Decision Evaluation with their existing scripts (`deploy/install-*.sh --dry-run`, then real). Each copies the whole lab tree and runs its self-tests before switching the `current` link. Migrations `m002` apply additively on first run; existing rows are untouched.
4. Run `sh deploy/verify-correction-integration.sh` (read-only).
5. Web application: deploy the Go server and `web/dist` separately.

## Expected first observations
* `schema_migrations` = `[1, 2]` for Fusion and Decision Evaluation; the Rehabilitation correction tables exist.
* Decision Evaluation `lineage.json` lists existing proposals as `PROPOSED` / `PROPOSAL_ONLY`, including `C-76d7e23f35626886`.
* Until Fusion has run once with the new code, health shows `PROPOSAL_CONSUMER_NOT_DEPLOYED` (WATCH). After its next analysis the production proposal should become `REJECTED_WITH_REASON`.
* `fusion/corrections.json` appears after Fusion's next publish.

## Dependencies
Fusion must be upgraded **with** Decision Evaluation for the loop to close. The Fusion test suite's cross-engine lifecycle test is skipped when `decision-evaluation` is not beside the release; it was run from a full checkout.

Route inventory: 146 research routes (`/api/research/fusion/corrections` and `/api/research/decision-evaluation/lineage` added). Required environment: unchanged. No sudo is needed by anything new. Nothing here affects Track A.
