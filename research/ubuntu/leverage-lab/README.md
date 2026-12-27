# Autonomous Leverage Exploration, Dynamic Margin Allocation and Learning Engine

**ISOLATED RESEARCH ONLY. NO PRIMARY PORTFOLIO INFLUENCE. MAXIMUM LEVERAGE 20x. NO REAL FUNDS.**

For every eligible BTC/ETH opportunity that Central Decision Fusion (or, for opportunities Fusion did not take, Central Intelligence) produced, this engine asks a question the primary
portfolios never answer: *what would have happened at every other permitted leverage, margin and sizing, and at no trade at all?* It registers the whole alternative universe **before any
outcome exists**, settles it later through the shared position-specific simulator, learns from the settled evidence, runs isolated virtual portfolios that act on what it learned, remembers
its mistakes, and lets a bounded set of challenger policies compete against a frozen original, judged by an independent evaluator.

It does not trade, does not change any decision of Central or Fusion, and cannot raise any leverage above 20x. Its output is research evidence and a dashboard.

| Question | Where it is answered |
|---|---|
| What is registered per opportunity? | [EXPLORATION_PROTOCOL.md](EXPLORATION_PROTOCOL.md) |
| How is margin chosen and sized? | [MARGIN_PROTOCOL.md](MARGIN_PROTOCOL.md) |
| How does it learn, and what may it change? | [LEARNING_PROTOCOL.md](LEARNING_PROTOCOL.md) |
| What counts as improvement? | [EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md) |
| What does the dashboard read? | [SNAPSHOT_CONTRACT.md](SNAPSHOT_CONTRACT.md) |
| How is it built, and what is reused? | [ARCHITECTURE.md](ARCHITECTURE.md) |
| How does Codex deploy it? | [HANDOFF.md](HANDOFF.md) |

## Modes (one bounded tick each)

| Mode | Guard | What it does |
|---|---|---|
| `observer` | light | registers new opportunities and their full scenario universe (read-only on Fusion and Central) |
| `settlement` | light | settles due scenarios in bounded, checkpointed batches; advances the isolated virtual portfolios |
| `learning` | heavy | learning examples, mistake memory, bounded challenger lifecycle |
| `evaluator` | heavy | independent matched evaluation, coverage, full snapshot publication |
| `status` | - | migration and self-description only |

```text
python3 -IBS engine.py --root ~/leverage-lab --home ~ --mode status
python3 -B test.py            # 84 tests, synthetic data only, never touches a real home directory
sh launch.sh manual observer  # one sandboxed tick (Landlock, systemd-run, jevlabs.slice)
```

## Hard rules enforced in code and in the database

* Leverage is an integer in 1..20 (0 only for the explicit no-trade benchmark). `configuration.check_leverage` rejects bool, None, NaN, infinity, fractions, negatives and anything above 20;
  the scenario table has `CHECK (leverage BETWEEN 1 AND 20)`; the loader refuses a protocol whose hard limits or leverage grid differ.
* Every decision, scenario, result, ledger event and evaluation is append-only (database triggers). Nothing is edited after the fact.
* The engine opens Central's and Fusion's databases read-only and writes only inside its own root and publish folder.
* There is no financial simulator in this engine. Settlement is `execution-lab/simulation` with Central's hash-pinned mechanics, loaded unmodified. If either is missing, nothing is settled.
* Missing evidence is never zero. It is recorded as `UNRESOLVED`, `INFEASIBLE`, `PARTIAL_EVIDENCE` or `MISSING_MARKET_DATA` and is excluded from learning.
