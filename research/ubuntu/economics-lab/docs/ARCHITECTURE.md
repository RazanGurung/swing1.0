# Architecture

```
Fusion DB (read-only) --adapters--> engine.tick --> own append-only SQLite (state/economics.db)
Replay candle reader (read-only) --^                         |
                                                              +--> publish.py --> runtime/economics/*.json (atomic; manifest last)
                                                              +--> research-inbox/C-*.json  (modes that allow requests only)
Fusion correction.consume --reads--> research-inbox  (existing review path; never executes anything)
Go /api/research/economics/*  --reads--> publication    Research Lab pages --> Go API
```

One tick: register opportunities and decision-time snapshots -> mature outcomes from candles/counterfactuals -> fit calibration and payoff on matured data only -> store decision-time estimates (an opportunity that has already matured never gets a "prediction") -> error classes and mistake memory -> selection-bias assessment -> hypotheses -> dependency check -> bounded challengers -> walk-forward -> proposals (only in permitted modes) -> publish.

Modules: `economics_core` (pure EV arithmetic, byte-identical copy in fusion-lab), `model` (incumbent reproduction and rejection explanation), `calibration`, `payoff`, `bias`, `opportunities`, `actions` (joint action evaluation, 20x ceiling), `errors`, `research`, `evaluate`, `db`, `snapshots`, `adapters`, `engine`, `publish`, `cli`.

The engine writes only its own database, reports and publication directory. It never writes Fusion, producer or Track A state.
