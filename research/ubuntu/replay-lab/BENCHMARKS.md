# Benchmarks and resource budget

Measured on the development machine (Windows 11, one Python thread, synthetic candles, Level 1). **Not a production figure**: the Ubuntu server's share is about one CPU under a 20 % quota in `jevlabs.slice`, so expect several times slower.

| Measurement | Result |
|---|---|
| Runner with a forecast double, 300 slots × 2 assets × 8 Fusion portfolios (4,800 decisions, 1,460 settled) | 27.7 s ⇒ 10.8 slots/s |
| Real Track B members, cold start at slot 2300, 100 slots × 2 assets × 8 portfolios (1,600 decisions) | 10.6 s ⇒ 9.4 slots/s, includes the first model fits |
| Member provider, incremental call after warm-up | about 0.01 s per asset-slot; first call over 2,500 bars 0.7 s |
| Process memory at the end of both runs | 56 MiB RSS |

Extrapolated, **not measured** (slots at 6 per day; assumes the measured ~10 slots/s; real member refits get slower as history grows): 1 day ≈ 6 slots ≈ 1 s; 30 days ≈ 18 s; 90 days ≈ 54 s;
1 year ≈ 2,190 slots ≈ 3.7 min; 5 years ≈ 10,950 slots ≈ 18 min on the development machine. A scheduled heavy run must still go through the shared guard (`~/jev-capacity/guard`, `jevlabs.slice`, 20 % CPU,
384 MiB); the guard is **not yet wired** into `run`, so no `run` timer is provided.
