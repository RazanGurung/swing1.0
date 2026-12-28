# Architecture

```
producers (read-only)            controller (own SQLite, append-only)             Fusion (owner of policy)
 fusion evaluator reports  --\
 decision-evaluation C-*   ---+-> intake -> evidence screen -> routing -> lifecycle -> gate -> bundle
 depth-evidence bridge     ---+                                              |           |
 replay publication        --/                                               |           v
                                                                             |    requests/A-*.json  ---> receiver.py (validates again, records,
                                                                             |                             applies via the existing lifecycle)
                                                      monitor <--- evaluator reports + decisions after promotion
                                                         |
                                                         +--> requests/R-*.json (safety / performance rollback) ---> receiver.py
                                          publish (atomic sections + manifest) ---> Go read-only API ---> Research Lab
```

Key decisions
- **The controller never writes Fusion's database.** The only write into Fusion's world is a JSON request file in `runtime/promotion/requests/`. Fusion's `receiver.py` is the single place a request becomes a policy change, through the same promote/rollback functions Fusion already uses.
- **An authorisation never lowers a gate.** Fusion still requires its own evaluator verdict, 100 matched opportunities and 16 prospective weeks; the request only supplies the human-equivalent "authorised" flag that PROPOSAL-origin challengers need.
- **Everything is append-only** (`pm_*` tables with triggers). State changes are idempotent transitions keyed by (candidate, idempotency key).
- **Bounded**: one tick, 90 s runtime, 160 MB, 10% CPU, Landlock read-only sources, own write directories only, started through the shared guard in `jevlabs.slice`.
- The 20x ceiling is a hard limit in the frozen protocol, in bundle validation, in the gate (`LEVERAGE_CEILING`) and in the receiver.
