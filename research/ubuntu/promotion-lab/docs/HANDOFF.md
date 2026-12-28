# Handoff to Codex

Branch `feature/autonomous-knowledge-promotion` (based on `feature/autonomous-historical-replay` fefabc6). Local only: not pushed, not merged, nothing deployed.

1. Review `research/ubuntu/fusion-lab` changes first (migration 3, `receiver.py`, three hooks). They are the only edits to an existing engine.
2. Confirm Fusion's real database accepts migration 3 on a COPY before deploying. This branch now includes Codex's deployed pre-decision integration byte-for-byte (see FUSION_INTEGRATION.md); diff the release you build against `~/fusion-lab/current` and expect only the additive receiver/correction files to differ.
3. Fusion tests: 143 pass (Windows 3.13 and Linux 3.10). Promotion tests: 50 pass (both). Replay lab: 124 pass.
4. Go: `go build ./...`; tests pass for `./cmd/server ./internal/middleware ./internal/research ./internal/config ./internal/handlers/http`. 10 new GET routes under `/api/research/promotion/`; `deploy/releases/route-inventory.json` was regenerated.
5. Frontend: research-lab tests 380 pass (full suite 2397 passed before the Paper Trading view was added); `web/dist` rebuilt and committed. Browser-checked in headless Chrome against a synthetic lab (not production).
6. Set `PEZ_RESEARCH_PROMOTION_DIR` if the publish directory is not `<research dir parent>/promotion`.
7. The controller writes only: its own `state/locks/logs/reports`, `runtime/promotion/` sections and `runtime/promotion/requests/`.
8. Fusion must read `runtime/promotion/requests/` (receiver) — it is created by the controller; Fusion's config points at it.
9. Stage with `deploy/install-promotion-engine.sh --staged`, link `current`, run `verify-promotion-engine.sh`.
10. First run: `--transient-shadow` (one OBSERVE_ONLY tick). Expect FUSION state read, 0 or few findings, no requests.
11. Check that the tick stays within 90 s / 160 MB; record real numbers (none measured on production).
12. Persistent timer: install `promotion-engine-tick.{service,timer}` yourself after Track A verification; the script refuses by design.
13. Unit names must stay `promotion-engine-*`.
14. No `daemon-reload` before 2026-12-31T17:24Z.
15. Never read `/etc/jev/lan.env`; never rewrite the crontab.
16. Mode stays OBSERVE_ONLY. Do not call `set-mode` for an automatic mode without a human decision, a finished Track A window, `--track-a-verified`, `--deployment-verified` and Fusion's receiver present.
17. Adapter inputs to confirm against real data: depth bridge (`snapshots`, `ticks`, `summary.audit`), Decision Evaluation `C-*.json`, Fusion evaluator `ev_reports`, replay publication.
18. The depth bridge adapter was written from the schema Codex described; verify on `depth-evidence-v1/state/bridge.sqlite`.
19. Expected today: zero eligible promotions, zero prospective weeks, verdict NO_AUTONOMOUS_CHANGE or LEARNING_IN_PROGRESS.
20. The ETH depth scenarios must show as ONE independent opportunity and zero promotion permission.
21. BTC incomplete records must show as zero eligible.
22. Check the Research Lab pages in a browser against the first real publication.
23. Check that Central's paper portfolio and the frozen benchmark are unchanged after the first tick (the isolation tests assert this on synthetic data only).
24. Known limitation: no receiver exists for weighting, regime, entry/exit timing, leverage selection, liquidity execution or calibration candidates; these are recorded as blockers.
25. Known limitation: holdout/walk-forward testing and replay experiment submission are not driven by the controller.
26. Known limitation: follow-up research after a failure is recorded, not generated.
27. Known limitation: AUTOMATIC_PAPER_CANARY has no separate virtual-capital portfolio.
28. Known limitation: Fusion's native PATTERN-origin promotions are recorded but cannot be blocked by the controller.
29. Paper Trading: a new "Champion & Challengers" selector option shows each Fusion portfolio's current role and policy version. Not shown: trade-level before/after-promotion flags (the publisher does not provide them).
30. Rollback of the deployment: `rollback-promotion-engine.sh --apply` (own units and link only). A policy change is reversed by the controller or Fusion's lifecycle, not by deleting files.

The still-unanswered question from earlier: `feature/autonomous-historical-replay` (fefabc6) is committed locally and not pushed.
