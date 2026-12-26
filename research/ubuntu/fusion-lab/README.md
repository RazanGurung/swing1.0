# Central Decision Fusion ("Fusion")

**AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL**

Fusion is a second, independent decision-maker that competes with the existing Central Intelligence in its own virtual portfolios. It reads Central
read-only, consumes the published decision-time output of the five intelligence engines (market regime, model rehabilitation, dynamic weighting, risk and
capital, entry and exit) plus the knowledge layer, and records what it would do, with an immutable 22-stage record for every decision. No trade is a real,
measured decision.

Existing Central is never reset, modified or controlled. Fusion cannot place a real order: it has no exchange client, key or order path, and its leverage
is limited to 20x at the configuration, decision, execution and database levels.

| Where | What |
|---|---|
| `protocols/protocol_v1.json` | frozen protocol `fusion-protocol-v1` (hard limits, policies, evaluation and learning bounds) |
| `pipeline.py` | the pure 22-stage decision function |
| `portfolio.py`, `simlib.py` | event-sourced paper ledger on the shared simulation library (no private simulator) |
| `engine.py` | modes `status`, `observer`, `positions`, `analysis`, `evaluator` |
| `evaluator.py` | independent read-only comparison (own database) |
| `analysis.py` | attribution, counterfactuals, mistake memory, bounded challenger lifecycle |
| `publish.py` | atomic snapshots under `~/jev-lab/research/runtime/fusion/` |
| `launch.sh` | sandboxed launcher (Landlock, shared guard) |
| `tests/` | 95 tests on synthetic data; `python -B test.py` |

Run the tests: `python -W ignore -B test.py`. On the server the installer runs them against the deployed execution library
(`FUSION_EXECUTION_LAB`, `FUSION_CENTRAL_SRC`). Other documents: ARCHITECTURE, DECISION_PROTOCOL, PORTFOLIO_ACCOUNTING, LEARNING_PROTOCOL,
EVALUATION_PROTOCOL, SNAPSHOT_CONTRACT, HANDOFF.
