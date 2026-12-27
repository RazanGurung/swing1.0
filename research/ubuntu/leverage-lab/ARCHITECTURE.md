# Architecture

```text
 Fusion decisions (read-only)      Central ledger / orders (read-only)      paper-feed marks, rates / archived books (read-only)
            \                                |                                       /
             `----------> sources.py (causal reads, as-of decided_ms) <-------------'
                                   |
                         opportunities.py  --- registers the whole universe, once, before any outcome --->  leverage_opportunities / _context / _scenario_specs / _settlement_queue
                                   |
                         settlement.py  --- execution-lab/simulation.settle (Central's pinned mechanics) --->  leverage_scenario_results / _liquidations / _funding_events
                                   |
                  portfolios.py + learn.py  --- 15 isolated $10,000 virtual portfolios, event-sourced ledger --->  leverage_positions / _ledger / _equity_history / _model_predictions
                                   |
              analysis.py (mistakes, challengers)      evaluator.py (matched comparison, Holm, block bootstrap)
                                   |
                              publish.py  --->  jev-lab/research/runtime/leverage-intelligence/*.json  ---> Go read-only API ---> dashboard
```

## Reuse inventory (nothing below was copied or re-implemented)

| Reused | From | How |
|---|---|---|
| Position-specific settlement: margin, fees, slippage, funding, liquidation, exits | `execution-lab/simulation`, `execution-lab/exits` | `simlib.Sim` imports them unmodified; `CachedMarket` only memoises read-only look-ups |
| Central's margin, execution and bridge mechanics | `central-lab/{margin,execution,bridge}.py` | loaded through the simulator; SHA-256 pins verified (CRLF-normalised) |
| Opportunity universe, decision time, plan entry/exit | Fusion `fusion_decisions` (+ Central `decisions`/`orders`) | read-only `sources.py` |
| Market features (volatility bucket, regime label when published) | feed `marks`, Fusion decision `regime` | causal: only observations at or before the decision time |
| Resource guard, heavy/light lock, `jevlabs.slice` | `~/jev-capacity/guard` | systemd units and installer |
| Sandbox pattern (Landlock + `systemd-run`) | Fusion `launch.sh` | same structure, own paths |
| Snapshot envelope, atomic publication, manifest-last | Fusion `publish.py` | same contract shape |
| Statistics (block bootstrap, Holm) and resource sampling | Fusion `stats.py`, `resources.py` | copied verbatim (module names must stay importable per engine) |
| Read-only Go API, route policy, route inventory | `internal/research` | `leverage.go` added beside the other engines |
| Dashboard shell, navigation, chart helpers | `web/src/research-lab` | `pages-leverage.js` registers 13 pages and 3 Paper Trading views |

## What is new

Scenario universe construction (`scenarios.py`), evidence classification (`settlement.classify`), hierarchical-shrinkage learner (`learn.py`), the portfolio state machine and reconciliation
(`portfolios.py`), mistake detection and the challenger lifecycle (`analysis.py`), the matched evaluator (`evaluator.py`), and the publication contract (`publish.py`).

## Isolation boundaries

| Boundary | Enforcement |
|---|---|
| No write to Central, Fusion, feed, archive, execution lab | `mode=ro` connections; Landlock grants read-only on those directories; an integration test hashes every sibling database and the three pinned files before and after a full cycle |
| No write outside `~/leverage-lab` and the publish folder | Landlock rules in `launch.sh`; an integration test lists files modified outside the two folders |
| No network | `SystemCallFilter=~@network-io`; no provider, no model download |
| Bounded resources | 256 MB, 20% CPU, `Nice=19`, idle IO, 180 s (light) / 270 s (heavy), one tick at a time per mode (`flock`), shared heavy lock for learning and evaluator |
| No primary influence | the engine has no write path to any decision or order; the dashboard has no control |

## Database

One SQLite file, `~/leverage-lab/state/leverage.db`, WAL. 30 tables created by migration 1. The tables listed in `database.IMMUTABLE` carry `BEFORE UPDATE` and `BEFORE DELETE` triggers that abort.
Mutable working state is limited to the settlement queue, task state, engine runs, challengers (their history is the append-only `leverage_challenger_events`) and the coverage cache.
