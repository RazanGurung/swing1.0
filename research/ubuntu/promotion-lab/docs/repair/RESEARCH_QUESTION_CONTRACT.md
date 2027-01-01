# Research-question contract

Every untemplated question (`questions._free_question`) records: the observation, population and evidence, the competing explanations (at least two, registered before testing), what each predicts, the capability required to test it (`CAPABILITY`), the cheapest discriminating test, what would falsify each explanation, and the evidence class the answer can reach. Questions generated from discoveries use the `DS_COMPETING` explanation set; questions from the process scan use `PROCESS_EXPLANATIONS`.

A question closes only through `question_resolutions` with a disposition (PROPOSALS_REJECTED, NO_REACHABLE_CORRECTION, PROPOSALS_EXPIRED, PROPOSALS_PROCEDURALLY_CLOSED or an experiment verdict). Closing for lack of capability is recorded as such; it is not a finding.
