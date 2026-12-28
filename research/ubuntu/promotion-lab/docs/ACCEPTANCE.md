# Acceptance status

Vocabulary: COMPLETE_AND_TESTED, IMPLEMENTED_AWAITING_REAL_EVIDENCE, IMPLEMENTED_NOT_PRODUCTION_VERIFIED, PARTIALLY_IMPLEMENTED, DISCONNECTED, BLOCKED_BY_DEPENDENCY, NOT_IMPLEMENTED. "Tested" means tested here (Windows Python 3.13, Linux Python 3.10, Go, vitest) against real Fusion engines in temporary homes and synthetic fixtures. Nothing was run against Ubuntu production data.

| Area | Status | Note |
|---|---|---|
| Evidence classes, permission matrix, blocking flags | COMPLETE_AND_TESTED | |
| Independent-opportunity accounting (ETH 366 = 1, BTC 368 incomplete = 0) | COMPLETE_AND_TESTED | Experiments A and B equivalents in `tests/` |
| Intake adapters: fusion, decision-evaluation | COMPLETE_AND_TESTED | idempotent, revisions, quarantine |
| Intake adapter: depth-evidence bridge | COMPLETE_AND_TESTED | schema from Codex's description; not run against the real bridge DB |
| Intake adapter: historical replay | PARTIALLY_IMPLEMENTED | reads the publication only; contributes 0 independent opportunities |
| 24-state lifecycle, append-only ledger | COMPLETE_AND_TESTED | |
| Routing for supported types (6) | COMPLETE_AND_TESTED | |
| Routing for unsupported types (weighting, regime, entry/exit timing, leverage selection, liquidity execution, calibration) | BLOCKED_BY_DEPENDENCY | explicit blocker recorded; no receiver exists in those engines |
| Holdout / walk-forward driver, replay experiment submission | NOT_IMPLEMENTED | states exist; nothing drives them |
| Prospective shadow evidence | IMPLEMENTED_AWAITING_REAL_EVIDENCE | relies on Fusion's challenger portfolios; 0 prospective weeks exist |
| Independent promotion gate (16 requirements) | COMPLETE_AND_TESTED | floors cannot be lowered |
| Immutable policy bundles | COMPLETE_AND_TESTED | |
| Fusion receiver + atomic activation + receipts | COMPLETE_AND_TESTED / IMPLEMENTED_NOT_PRODUCTION_VERIFIED | proven against the real Fusion lifecycle in temp homes; not deployed |
| Safety rollback and performance rollback | COMPLETE_AND_TESTED / IMPLEMENTED_NOT_PRODUCTION_VERIFIED | Experiment E equivalent; fail-closed pause when no previous champion |
| Frozen Fusion benchmark, Central untouched | COMPLETE_AND_TESTED | asserted in isolation tests |
| Failure classification (18) and follow-ups (7), retry budget | COMPLETE_AND_TESTED | follow-ups are recorded, not auto-generated: PARTIALLY_IMPLEMENTED for generation |
| Conflict prevention (one outstanding request, cooldown) | COMPLETE_AND_TESTED | |
| Independent self-improvement verdicts + origin classification | COMPLETE_AND_TESTED / IMPLEMENTED_AWAITING_REAL_EVIDENCE | no real post-promotion evidence exists |
| Automatic paper promotion | IMPLEMENTED_NOT_PRODUCTION_VERIFIED | disabled by default; cannot be enabled before 2026-12-31T17:24Z |
| Automatic paper CANARY | PARTIALLY_IMPLEMENTED | no separate virtual-capital portfolio; treated like promotion in the receiver |
| Publication + Go read-only API (10 routes) | COMPLETE_AND_TESTED | 162 research route tests; route inventory regenerated |
| Research Lab group "Autonomous Evolution & Promotion" (9 pages) | COMPLETE_AND_TESTED | frontend tests pass; checked in a real browser against synthetic-lab publications (see Browser verification), not against production data |
| Paper Trading selector "Champion & Challengers" (current / previous / frozen / challengers, policy version, parameter change vs previous champion) | COMPLETE_AND_TESTED | added to the existing selector on Portfolio Overview, Open Positions and Trade History; falls back to Fusion's own roles when the promotion publication is missing. Trade-level before/after-promotion flags are NOT published, so none are shown |
| Browser verification | IMPLEMENTED_NOT_PRODUCTION_VERIFIED | real Chrome (headless, DevTools protocol) against the built UI; the data was the REAL Fusion and promotion publishers' output from a synthetic test lab (one promoted challenger with a verified receipt), served by a local stub that wraps files like the Go service. The real Go server was not used (it waits for live exchange history) and no production data was shown |
| Deployment scripts (install / verify / rollback) | IMPLEMENTED_NOT_PRODUCTION_VERIFIED | rehearsed under WSL with a temporary home |
| Production-shaped Experiment C (ineffective correction) and D (full lifecycle) | COMPLETE_AND_TESTED | synthetic evidence, labelled as such |
| Evidence that JEV improves itself | IMPLEMENTED_AWAITING_REAL_EVIDENCE | not established, and not claimed |
