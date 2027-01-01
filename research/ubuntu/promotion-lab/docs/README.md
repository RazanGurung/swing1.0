# Promotion controller (AMKT) — Autonomous Knowledge Transfer, Promotion and Rollback

PAPER RESEARCH ONLY. No real funds, no exchange credentials, maximum leverage 20x, never clamped.

The controller connects engines that already exist. It does not simulate, evaluate or generate research of its own.

1. It **ingests** findings from Fusion, Decision Evaluation, the depth-evidence bridge and Historical Replay (read-only adapters) and screens each one for evidence class and independent opportunity count.
2. It **routes** an eligible finding to the engine that owns it. Types with no receiver are recorded as explicit blockers, never converted into an unrelated change.
3. It **follows** the candidate through a 24-state lifecycle, using Fusion's own challenger portfolios and the independent evaluator's stored comparisons.
4. When — and only when — every gate requirement holds, it writes a validated, immutable policy bundle and an authorisation request file. Fusion's receiver validates it again and applies it through Fusion's existing lifecycle.
5. It **monitors** the promoted policy, issues safety rollbacks immediately and performance rollbacks on independent evidence, and classifies every failure.
6. It publishes an independent, plain-language answer to "is JEV improving on its own?" (never "yes" without recorded post-promotion evidence).

Default mode is `OBSERVE_ONLY`. Nothing here is activated, deployed or pushed by this branch. See `DEPLOYMENT.md`, `HANDOFF.md` and `ACCEPTANCE.md`.

Layout: `promotionlab/` code, `protocols/promotion_protocol_v1.json` (frozen), `deploy/` scripts, `launch.sh` + `run.py` entry points, `tests/`, and the Fusion-side receiver in `fusion-lab/receiver.py`.
