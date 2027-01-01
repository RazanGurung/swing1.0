# LLM research integration (c12)

**Status: NOT_IMPLEMENTED in this phase; boundary documented.** Modes: DETERMINISTIC_ONLY, SINGLE_MODEL, TWO_MODEL_SEQUENTIAL, THREE_MODEL_SEQUENTIAL, DEFERRED, DISABLED. One model is loaded at a time. The LLM has no authority over trades, leverage, SQL, shell access or promotion, and is not in the decision path (no reference from `fusion-lab/pipeline.py`). Existing `reasoning_*.py` modules are unchanged. No inference is enabled or run; no inference service or scheduler was added.
