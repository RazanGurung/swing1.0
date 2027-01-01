# Paired Replay Ownership

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

Two implementations exist: the private legacy workspace (`deploy/ubuntu-v3/home/correction-shadow-f43e4ce`) and the integrated `promotionlab/evolution/paired.py`. Ownership is a file `paired_replay.owner` with values LEGACY_PRIVATE (default), INTEGRATED, DISABLED; an unknown value means DISABLED. Exactly one owner runs. The integrated engine adopts a legacy result (`ADOPTED_LEGACY`) instead of recomputing. Moving to INTEGRATED is a deliberate post-freeze decision.
