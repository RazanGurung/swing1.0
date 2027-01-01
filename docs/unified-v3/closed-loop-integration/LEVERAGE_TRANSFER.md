# Leverage transfer (c16)

**Status: NOT_IMPLEMENTED (MISSING_CONSUMER). Specified here only.**

No module in `fusion-lab` reads leverage research; Fusion prices 1x-20x itself. The minimum change is a shadow-only challenger that reads a *validated* leverage policy and falls back to Fusion's existing behaviour when the advice is missing or stale. Requirements: count independent opportunities, not scenarios; quarantine empty examples; never mutate a frozen protocol; never exceed the 20x ceiling; off by default; compare against the unchanged baseline on matched opportunities. It needs the deployed Fusion (`abe34a3-pre1`) as its base, which is a Codex decision. No code was written.
