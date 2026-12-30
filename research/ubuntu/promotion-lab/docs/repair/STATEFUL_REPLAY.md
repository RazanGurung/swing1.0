# Stateful replay

Defect: replaying a long history in weekly ranges settled every open position at each range edge, so chunked replay disagreed with one continuous run.

Repair (replay-lab): `run(..., drain=False)` stops after the last slot's decision; maturities of earlier decided slots that fall in later ranges are scheduled there. `_level` falls back to the persisted `rp_decisions.evidence_level`, so a restart does not depend on in-memory state. `stateful.run_continuous` runs chunks (default 42 slots), drains only the final chunk, records `CHUNK_FINISHED` events for resume and checks boundaries. `stateful.report` keeps five evaluation modes separate.

Tests: chunked equals continuous at chunk size 4 (the case that exposed the defect), resume after interruption, boundary checks. Default `drain=True` behaviour is unchanged (133 replay-lab tests pass). Not run on a real archive.
