# Reference Source Classification

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

`deploy/ubuntu-v3/reference-classification.tsv` classifies the 240 reference-only entries (heuristic, byte comparison plus directory semantics): SUPERSEDED 60, DISABLED_PREPARATION 46, ACTIVE_SOURCE_ALREADY_INCLUDED 31, REQUIRES_UBUNTU_VERIFICATION 27, HISTORICAL_RESEARCH_ONLY 27, LEGACY_IMPLEMENTATION 22, ACTIVE_SOURCE_REQUIRES_PORT 12, PRIVATE_RUNTIME_DEPENDENCY 9, ACTIVE_EXTERNAL_DEPENDENCY 6. The 12 ACTIVE_SOURCE_REQUIRES_PORT entries include files that `dispatch.py` executes but that are not in sources.tsv (for example audit.py, paths.py).
