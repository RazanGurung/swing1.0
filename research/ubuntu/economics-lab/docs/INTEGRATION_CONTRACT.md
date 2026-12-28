# Integration contract

* Fusion: `economics_core.py` (byte-identical copy; a test asserts equal sha256) is imported by `pipeline.py`; economics parameters take effect only when a policy defines them. `correction.consume` also scans `economics/research-inbox` (same contract, same review). Incumbent records and hashes are unchanged when no economics parameter is present.
* Promotion: economics categories are routed as `NO_FUSION_RECEIVER` (promotion protocol v1 refuses new rules and is frozen). Canary/promotion of economics parameters needs promotion protocol v2 and a bundle schema that may add them. Not built here.
* Modes map to promotion modes; CANARY_PAPER / APPROVED_PAPER are refused before Track A's window ends (2026-12-31T17:24:00.799Z) and without explicit Track A and deployment verification flags.
* API: `/api/research/economics/{summary,health,decisions,expected-value,calibration,abstentions,mistakes,challengers,integration,provenance}`, read-only.
