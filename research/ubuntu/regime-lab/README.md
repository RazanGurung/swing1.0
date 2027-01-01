# Market Regime Intelligence Engine (MRI)

Shadow research only. No active trading influence. Absolute leverage ceiling 20x (the engine issues no leverage at all).

MRI classifies BTC and ETH 4h market conditions causally, remembers every classification immutably, forecasts regime transitions before they happen,
learns from its own mistakes with bounded challenger research, and evaluates itself against predeclared targets that do not depend on its own labels.
It publishes `regime-v1` snapshots that the weighting, risk and execution engines already read, and an optional reader in the rehabilitation engine.

Python standard library only. Software `regime-engine-0.1.0`, protocol `protocols/protocol_v1.json` (frozen; a changed protocol raises, it is never silently reloaded).

## What it does

| Question | Where |
|---|---|
| What regime is each asset in? | `classify.py`: 9 regimes (bullish / bearish / sideways x low / normal / high volatility) plus an explicit `unknown` abstention |
| How confident, and is that honest? | confidence is `uncalibrated_margin`, never a probability; abstains when evidence is thin or data has a gap |
| Is a change real? | raw label vs confirmed label with hysteresis (`confirm_bars = 2`); transition kinds, durations, next-regime matrix, shrunk hazard forecasts (`transitions.py`) |
| Did it work? | `evaluate.py`: variance-forecast QLIKE by volatility class, signed directional edge, Brier/log-loss of stored forecasts; moving-block bootstrap, Holm correction |
| What did it get wrong? | `learning.py`: FALSE_TRANSITION, DIRECTION_CONTRADICTED, LATE_SHOCK_DETECTION, EXCESSIVE_SWITCHING recorded as immutable mistakes, never retried |
| Can it improve? | bounded challengers (max 3 active, 1 new per run): backtest, 3-segment walk-forward, prospective shadow, review. A validated challenger is only *recorded*; the published incumbent never changes by itself |
| Who uses it? | `consumers.py` (read-only attribution of Central trades and model skill by regime), `publish.py` (snapshots) |

## Evidence classes (never mixed)

`PROSPECTIVE` (classified within 30 min of the candle close and its observation), `HISTORICAL_RECONSTRUCTION` (everything else, including any backfill after
downtime, which is never backdated), `INDEPENDENTLY_VALIDATED` (only a frozen review can set it: 16 prospective weeks, Holm-corrected, guardrails).

## Isolation

* Reads the existing candle store `~/jev-lab/research/storage/jev_market.db` with `mode=ro` (no second candle database). Reads sibling evidence read-only.
* Writes only `~/regime-lab/` and `~/jev-lab/research/runtime/regime/`. Contains no network client, no order path, no write to Central, paper trading, Track A or any sibling engine (tests assert this).
* Heavy analysis runs through the shared guard `~/jev-capacity/guard` in `jevlabs.slice`; the light observer is independent of heavy work.

## Tests

`python -B test.py` (66 tests, including real integration with the weighting, risk and execution adapters) and `python -B test.py --e2e` (19 end-to-end tests that run the real weighting, risk, entry/exit and rehabilitation engines against real published labels, including missing and stale fallback). Sibling-lab tests skip when the sibling labs are absent.
See `ARCHITECTURE.md`, `SNAPSHOT_CONTRACT.md` and `HANDOFF.md`.
