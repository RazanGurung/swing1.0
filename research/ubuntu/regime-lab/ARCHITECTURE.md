# MRI architecture

```
candle store (read-only) --> sources.py --> classify.py --> database.py (immutable) --> transitions.py --> evaluate.py
                                                                  |                        |                 |
                                                         engine.py (tick: light|heavy|status)  learning.py (mistakes, challengers)
                                                                  |                                          |
                                           consumers.py (read-only Central/weighting evidence)       publish.py --> runtime/regime/*.json (+manifest last)
```

## Causality
A label for candle *i* has `start_ms` = the candle close and `available_ms` = the running maximum of every `observed_ms` of every candle its features used.
A consumer asking for time *t* gets the newest label with `start <= t` and `available <= t`. Expanding percentiles use only prior bars. Outcomes used for
evaluation are read only after they mature. Stored classifications are never replaced; a recomputation that disagrees records a `CLASSIFICATION_DIVERGED`
incident, a source bar that changed records `BAR_CHANGED_AT_SOURCE`.

## Algorithm (`deterministic-4h-v1`)
Direction: z = net return / sqrt(sum r^2) over 42 returns; |z| >= 1.0 is trending. Volatility: expanding percentile of trailing RMS (cuts 1/3, 2/3; minimum 180 bars of history, else `unknown`).
Secondary characteristics: trend strength/persistence, momentum acceleration/exhaustion, volatility ratio/phase, breakout/failed breakout, support/resistance distance,
displacement, mean-reversion, consolidation, abnormal move, volume participation, short/daily/long timeframe directions with a conflict flag. Liquidity is null with a stated reason (no data source).

## Schedules (UTC, 4h-aligned; labels only change at a candle close)
Observer `*-*-* 00/4:06,16,26:30` (three attempts after each close); analysis `*-*-* 00/4:47:30`. No other engine uses these offsets.

## Failure behaviour
Missing/invalid candles produce `unknown` and a source-health row; an interrupted publication keeps the previous manifest and the next tick recovers; a crash mid-store rolls back;
a lock prevents overlapping runs; a resource-pressure deferral is recorded, not retried in a loop.
