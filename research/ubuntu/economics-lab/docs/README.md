# Economics lab — Autonomous Expected Value and Trade Economics Calibration Engine

Paper research only. Read-only toward every other system. Default mode `OBSERVE_ONLY`. Maximum leverage 20x, never changeable. Not a new trading system: it is the economic reasoning layer Fusion's expected-value stage already contains, made explicit, calibrated, testable and correctable.

Package `economicslab`; runtime `~/economics-lab/`; publication `~/jev-lab/research/runtime/economics/`; units `economics-engine-*` (never `jev-*`).

Documents: ARCHITECTURE, REUSE_MATRIX, ECONOMIC_PROTOCOL, CALIBRATION_PROTOCOL, EVIDENCE_PROTOCOL, SELECTION_BIAS_PROTOCOL, LEARNING_PROTOCOL, EVALUATION_PROTOCOL, INTEGRATION_CONTRACT, DEPLOYMENT, BENCHMARKS, ACCEPTANCE, HANDOFF.

What the production audit found, and what this engine does about it: every one of Fusion's 24 primary opportunities was rejected at stage 14 because the edge does not cover costs (average gross 0.01587%, costs 0.12816%, net -0.11229%, break-even confidence 57.175%). The arithmetic is correct. Relaxing thresholds never produced a positive expected value (0 of 24 for all seven variants), so challenger-001 (min_edge 0.020 -> 0.015, hurdle 0.50 -> 0.375) cannot change any rejection. The engine therefore (1) reproduces the incumbent arithmetic exactly, (2) tests whether stated probabilities are calibrated, whether payoffs are asymmetric and whether costs are mis-estimated, (3) refuses to start a challenger that provably cannot change a recorded decision, and (4) never turns a pile of scenarios into a pile of observations.
