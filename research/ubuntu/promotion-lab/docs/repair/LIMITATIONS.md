# Limitations

| Item | Status |
|---|---|
| Status reconciliation, reach screen, discovery, process scan, lifecycle contract | COMPLETE_AND_TESTED on synthetic fixtures; never run on production data |
| Model accountability (`accountability.py`) | IMPLEMENTED_AWAITING_REAL_EVIDENCE; no adapter to the real V1/V2 member-probability archives |
| Historical experiment registry | COMPLETE_AND_TESTED; executor to replay-lab NOT_IMPLEMENTED |
| Provider variants for the 7 comparison configurations | NOT_IMPLEMENTED; `comparison_request` never selects a winner |
| Rehabilitation lifecycle reconciliation | NOT_IMPLEMENTED |
| Optional LLM reasoning for questions | NOT_IMPLEMENTED (deferred) |
| Stateful replay on a real archive | UNTESTABLE_WITH_CURRENT_DATA locally (no archive) |
| Ubuntu deployment, production integration | not done, by instruction |
| Any scientifically established improvement | none; nothing here claims one |

Discovery produces associations; correlated sources are not independent evidence; candle-bounded results are estimates, never confirmation.
