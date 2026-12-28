# Historical Replay & Learning engine

**HISTORICAL RESEARCH ONLY.** The replay engine lets JEV's existing decision machinery experience recorded market history at accelerated speed, in isolated simulated portfolios, and measures
how faithfully that reproduces recorded live behaviour. It reuses the real Central Decision Fusion pipeline, the real position-specific simulator, Central's pinned mechanics and the Track B
member engines. It never writes to a production database, never changes a live decision, never exceeds 20× leverage, and its results can never satisfy the 16-week prospective validation.

```
python -m replaylab inventory --home <home>                      # audit the canonical stores (read-only), record one immutable coverage run
python -m replaylab run --id EXP-1 --first-slot N --last-slot M   # replay decision slots into an isolated experiment
python -m replaylab publish --home <home>                         # atomically publish the read-only summary the Research Lab reads
```

Tests: `PYTHONDONTWRITEBYTECODE=1 python -W ignore -m unittest discover -s tests` (124 tests; all data is synthetic and labelled so).

Documents: [ARCHITECTURE](ARCHITECTURE.md) · [REUSE_MATRIX](REUSE_MATRIX.md) · [DATA_CONTRACT](DATA_CONTRACT.md) · [PROTOCOLS](PROTOCOLS.md) · [BENCHMARKS](BENCHMARKS.md) · [DEPLOYMENT](DEPLOYMENT.md) · [HANDOFF](HANDOFF.md)
