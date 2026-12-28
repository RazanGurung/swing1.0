# Reuse matrix

| Need | Existing implementation reused | Added here |
|---|---|---|
| Challenger portfolios, policy activation, rollback | Fusion `analysis.lifecycle()`, `portfolio`, `fusion_meta` | `receiver.py` (validated entry point only) |
| Independent evaluation of challenger vs champion | Fusion evaluator `ev_reports` | none (read only) |
| Correction proposals and diagnoses | Decision Evaluation `C-*.json`, Fusion `correction.py` | adapter |
| Execution/depth evidence | depth-evidence bridge `bridge.sqlite` | adapter (evidence class HISTORICAL_EXECUTION_SIMULATION, never promotion-eligible) |
| Historical experience | Historical Replay publication | adapter (replay cannot enable promotion) |
| Evidence-gate semantics | `fusion-lab/correction.py evidence_gate` | opportunity accounting and permission matrix |
| Resource control | shared guard, `jevlabs.slice`, Landlock launcher pattern | `launch.sh` |
| Dashboard/API | research envelope, `loadConsistent`, Research Lab page framework | 10 GET routes, 9 pages |
| New simulator / evaluator / strategy generator | **none built** | — |
