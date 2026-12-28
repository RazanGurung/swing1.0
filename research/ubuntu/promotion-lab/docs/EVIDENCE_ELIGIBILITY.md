# Evidence eligibility

Nine evidence classes, weakest to strongest: SYNTHETIC, HISTORICAL_PROXY, HISTORICAL_EXECUTION_SIMULATION, HISTORICAL_REPLAY, WALK_FORWARD, HOLDOUT, PROSPECTIVE_SHADOW, PAPER_OBSERVED, INDEPENDENTLY_VALIDATED. A claim is never stronger than its weakest input.

Seven dimensions per finding: origin, execution completeness, statistical reliability, decision-time availability, data quality, downstream feasibility, independent validation.

Permission matrix (YES / RESTRICTED / NO) per use: DIAGNOSTIC, CHALLENGER_GENERATION, PAPER_PROMOTION. Only prospective/paper/independently-validated evidence can reach YES for PAPER_PROMOTION. Ten blocking flags (for example incomplete execution, unavailable-at-decision-time inputs) force NO.

Independent opportunity accounting: scenario variants never add. 366 ETH depth scenarios (346 original + 20 controls) are ONE opportunity; 368 incomplete BTC records are ZERO; BTC and ETH in the same 4h bar are one screening cluster. Prospective count from historical evidence is always zero. These cases are covered by `tests/test_units.py` and `tests/test_e2e.py` (Experiments A and B equivalents).
