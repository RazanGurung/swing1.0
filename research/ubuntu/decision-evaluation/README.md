# Decision Evaluation & Evolution Engine

READ-ONLY EVALUATION / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20x.

This engine closes the learning loops that already exist in JEV. It asks, for **every** recorded decision (taken, rejected, profitable, losing, unresolved):

1. What happened financially, and what would the predeclared alternatives have done?
2. Was the decision supported by the evidence available at the time? (Profit does not prove a good decision; a loss does not prove a bad one.)
3. Does the same weakness recur across independent opportunities, and if so what bounded correction could be tested?
4. Is JEV genuinely improving, and who made each change (autonomous learning, a person, a deployment, an infrastructure fix, a data-source change, a new algorithm version)?

It is deliberately small. It runs **no simulation**, stores **no market data**, has **no portfolio**, and trades nothing. Alternatives come from the leverage engine's already settled scenarios; Fusion and Central are read only.

| What | Where |
|---|---|
| Registry, evaluation, coverage and health | `registry.py`, `evaluate.py`, `coverage.py` |
| Patterns, threshold replay, research questions | `patterns.py`, `thresholds.py`, `questions.py` |
| Independent improvement verification | `verification.py`, `skill.py`, `stats.py` |
| Publication (read by the Go API) | `publish.py` to `~/jev-lab/research/runtime/decision-evaluation/` |
| Frozen protocol | `protocols/protocol_v1.json` (sha256 recorded in the database) |
| Tests | `python -B test.py` (26 tests, real Fusion and leverage schemas) |

Documents: ARCHITECTURE.md (reuse inventory, loops), EVALUATION_PROTOCOL.md, LEARNING_PROTOCOL.md, INTEGRATION_CONTRACT.md, HANDOFF.md (deployment and the self-improvement readiness assessment).

Run by hand: `sh launch.sh manual evaluate` (light) or `sh launch.sh manual learn` (heavy, shared guard). Nothing runs continuously.
