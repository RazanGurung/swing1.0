# Autonomous Dynamic Model Weighting Engine (DMWE)

Learns, from verified outcomes only, **how much Central Intelligence should trust each of its six directional inputs for each
decision**, and when none of them deserves enough trust to act. It runs in **shadow mode only**: before a decision's target candle opens it
records the weights it would have used and the forecast that would have resulted, and later compares that record with what Central
actually did. It never changes Central's weights, decisions, orders, leverage or position sizing. Promotion level 3 (influencing Central) is
disabled by protocol and by a database CHECK constraint.

Standard library only. One bounded execution per timer tick, resumable from its own database. Runtime data lives outside Git.

## What it weights

Central's six probability inputs per asset (BTC, ETH): `price`, `activity`, `combined` (family `ml`) and `structure`, `levels`,
`volume_reference` (family `structure`). Central itself weights each member by its own recent Brier score inside its family and gives the
two families half each; the engine reproduces that rule exactly (`central_replica@1`, verified against the real `decide()` over ~80
decisions) so every alternative is judged on the same slots against the genuine incumbent.

## Weighting policies

All are instantiated from an approved catalog with frozen parameter grids (`protocols/protocol_v1.json`); nothing is hand-tuned live.

| Policy | Idea |
|---|---|
| `central_replica` | Central's own rule (incumbent) |
| `equal_member`, `equal_family` | simple benchmarks a learned method must beat |
| `long_term`, `recency` | skill over the whole history vs an exponentially decayed window |
| `reliability` | skill shrunk toward equal weight by effective sample size, calibration-aware |
| `diversity` | discounts members whose forecasts and errors duplicate another |
| `online_hedge` | multiplicative-weights learner |
| `hybrid`, `hybrid_gate` | blend of reliability and diversity, optionally abstaining when trust is low |

Added in 1.1 (frozen parameters in `protocols/extensions_v1.json`, version `weighting-extensions-v1`):

| Kind | What it is |
|---|---|
| `stacking` | non-negative, ridge-regularised logistic stack over the members' logits. It is refitted every 6 slots and uses only rows that settled before the refit boundary, with the same model versions, so it never sees an outcome it is being scored on. It falls back (and says so) while it has too little training data. |
| `regime_conditioned` | per-regime Brier skill, partially pooled toward overall skill. Registered only when Market Regime Intelligence labels are available; each decision uses a label frozen at decision time (provenance PROSPECTIVE or HISTORICAL_BACKFILL). |

The extension policies join the **same** Bonferroni family and the **same frozen 16-block review** (`protocols/protocol_v1.json`, sha256
`63490620...f115f639`, pinned by a test). Their only effect on the protocol is a larger family, which makes the review stricter.

### Preliminary diagnostics

`diagnostics.json` reports, per policy, the paired Brier gain over Central for the last 24 hours, 7 days, 30 days, 60 days and lifetime,
with a block-bootstrap interval where there are enough observations. Everything there is labelled `PRELIMINARY_DIAGNOSTIC` and
`statistically_confirmed: false`, shows progress toward the 16 required weekly blocks, and can never create a verdict.

### Net paper performance

`netpaper.json` re-settles the trades Central itself opened (same entry, margin, leverage and notional) under each strategy's direction.
Same side as Central reuses Central's recorded pnl unchanged; the opposite side is settled with Central's own `margin.py` and `execution.py`
(fee, slippage, funding, liquidation); an abstention is zero. Central's code is loaded only if its files match the sha256 pins in the
extensions protocol, otherwise the report is `UNAVAILABLE`. It does not simulate the intratrade budget stop, trades that Central closed at
a risk stop or liquidation are excluded, and there is no second trading engine. It is supplementary: only the Brier review decides.

## Constraints and transparency

Hard caps from the frozen protocol: member weight ≤ 0.45, family weight ≤ 0.65, per-decision change ≤ 0.05 (box projection onto the simplex,
so caps always hold; relaxations are flagged `RATE_LIMIT_RELAXED_FOR_CAPS`), newly introduced or changed model versions capped at 0.10
until 60 settled outcomes. Every shadow decision stores, per member: evidence status, settled observations, previous / proposed / final
weight, each adjustment applied, the evidence cutoff and any fallback. Models without enough evidence are excluded and the exclusion is
recorded, never treated as zero skill.

## Ensemble, abstention, deterioration

The combined probability, effective number of models, concentration, disagreement class and a transparent abstention reason (insufficient
eligible models, extreme disagreement, no trusted member) are stored per decision. Reliability (Brier, log loss, ECE, Platt slope, skill vs
50/50 and vs base rate, windows `recent/d7/d30/d90/d180/lifetime`), forecast and error correlation between members, and a
deterioration/recovery state (`STABLE, IMPROVING, WATCHLIST, DECLINING, DEGRADED, RECOVERING, INSUFFICIENT_EVIDENCE`) are re-estimated
on a schedule.

## Evidence rules

* A shadow decision is registered only while its target slot has **not yet opened**. Late ones go to `missed_opportunities` and are never reconstructed.
* Observations are frozen copies of Central's inputs; the outcome is recorded exactly once; shadow decisions, reviews and memory are immutable (triggers).
* Historical replay is labelled `HISTORICAL_RECONSTRUCTION` and is never mixed with prospective shadow evidence.
* Replay and learning use only outcomes settled before the decision (leakage tests flip later outcomes and require identical weights).
* A policy is reviewed **once**, after a fixed window of 16 weekly blocks: exact sign-flip test, Bonferroni correction over the challenger
  family, block-bootstrap interval, minimum margin 0.001 Brier, protected metrics (coverage ≥ 0.8 of the incumbent's calls, no material
  calibration or log-loss worsening) and it must also beat the equal-family benchmark.
* Verdicts: `RESEARCH_ACCEPTED, DEGRADED, NO_MEASURABLE_IMPROVEMENT, RESEARCH_REJECTED, SHADOW_TESTING, INSUFFICIENT_EVIDENCE`.
  Engine conclusions: `INSUFFICIENT_EVIDENCE, NO_CONFIRMED_IMPROVEMENT, DYNAMIC_WEIGHTING_UNDERPERFORMING, STATIC_WEIGHTING_CURRENTLY_PREFERRED`, or a confirmed improvement.
* Net paper performance (`netpaper.json`) is supplementary and never part of a verdict; it reports `NO_REFERENCE_TRADES` until Central has a usable closed trade.
* A research memory entry is written for every completed review (including failures) and consulted before new challengers are generated.

## Isolation

| Protected system | How it is protected |
|---|---|
| Central ledger (`central-lab/state/ledger.db`) | opened only through `database.read_only()` (`mode=ro`, `query_only`, short busy wait, no long transaction, never immutable mode). The launcher's Landlock rules grant read access to exactly that file. |
| Engine database | the only writable connection; `open_engine_db()` refuses protected paths. A test forbids `sqlite3.connect` elsewhere. |
| Models, forecasts, weights, orders, leverage | never written. |
| Track A, Track B (sealed holdout), ML engine, evaluators, paper trading | not read, not imported, not restarted. The unit is **not** named `jev-*` (Track A hashes those); the persistent install is refused before the verification window ends. |
| Optional engines (regime, rehabilitation, attribution) | read only through versioned snapshot contracts (`regime-v1`, `rehabilitation-v1`, `attribution-v1`) that no sibling worktree is touched to provide. Regime labels feed the regime policy; rehabilitation and attribution findings are attached to explanations as context and never change a weight (a test proves identical weights with and without them). |
| Schedules | crontab and existing timers are never edited. |

## Layout

```
engine.py            task scheduling and CLI (python3 -IBS engine.py --root ... --home ... --mode cycle --trigger timer)
configuration.py     members, statuses, verdicts, resource limits, path layout, PRODUCTION_ACTIVATION=False
protocols/protocol_v1.json   FROZEN thresholds and grids (stored with its sha256; never silently replaced)
database.py          migrations, immutability triggers, read-only connections
adapters/            central.py (read-only ledger source), optional.py (sibling-engine probes)
weighting/           policies.py, constraints.py, ensemble.py, analysis.py, history.py, shadow.py, replay.py
evaluation/review.py fixed-window independent comparison
learning/            catalog.py (approved challengers), memory.py (research memory)
reporting/export.py  atomic versioned snapshots, manifest written last
resources.py stats.py  resource pressure gate / deterministic statistics
tests/  test.py      ~60 tests on synthetic ledgers in temporary directories
launch.sh            sandboxed tick (Landlock, CPUQuota 20%, MemoryMax 256M, Nice 19)
```

## Running and testing

```
cd research/ubuntu/weighting-lab
python3 -IBS test.py                  # full suite, temporary databases only (about 6 minutes; end-to-end tests are slow)
python3 -IBS engine.py --root <state dir> --home <home dir> --mode cycle --trigger manual
```

Deployment files are in `deploy/` (`install-dynamic-weighting.sh`, `verify-dynamic-weighting.sh`, `rollback-dynamic-weighting.sh`,
`systemd/weighting-{observer,analysis}.{service,timer}`). Nothing is activated by the repository itself. See `HANDOFF.md` for the
integration and deployment notes, including the shared resource guard (`jevlabs.slice`, `/home/rajan/jev-capacity/guard`).

## Honest status

The infrastructure is complete; the scientific question is open. On the real server Central has only a handful of decisions and none
scored yet, so every estimate starts from zero evidence and every policy is `INSUFFICIENT_EVIDENCE` until enough 4-hour decisions settle
(a fixed review needs 16 weekly blocks, roughly four months). Until then the correct headline is "no confirmed improvement".
