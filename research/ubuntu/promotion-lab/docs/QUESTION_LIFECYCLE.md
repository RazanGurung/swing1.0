# Research-question lifecycle

`evolution/questions.py`. 15 states; terminal: RESOLVED_WITH_IMPROVEMENT, RESOLVED_WITHOUT_IMPROVEMENT, INCUMBENT_RETAINED, STOPPED_WITH_REASON.
Failures link to questions only through EXPLICIT records (a Decision Evaluation proposal naming its question, an `ev_proposals`/lineage group, or a resolution group). Unlinked failures are reported, never guessed.
State is derived (pure function) from what the owning components recorded; transitions are appended only on change; a terminal question that becomes non-terminal is recorded as REOPENED. The exact evidence shortfall is stated (calibration 16 of 80, abstention outcomes 16 of 30). A failed correction never closes a question. REQUIRES_NEW_CAPABILITY for 90+ days becomes STOPPED_WITH_REASON.
Tests: tests/test_questions.py (11). Limitation: the Decision Evaluation research-question DB is read-only; closing a question there remains that engine's decision.
