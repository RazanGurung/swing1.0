# Correction lifecycle (`research-lifecycle-v1`)

14 phases, 14 outcomes, defined once in `promotionlab/evolution/contract.py` as a `MAP` from (system, stored state) to (phase, outcome). Systems covered: DE_PROPOSAL, DE_QUESTION, PM_CANDIDATE, FUSION_PROPOSAL (including SUPERSEDED), EV_RESEARCH, EV_DISPOSITION. A cross-check test fails if any stored state in any of those systems has no mapping.

Path of one correction: weakness observed -> question registered with competing explanations -> reach screen -> proposal -> behavioural screening -> (rejected: reason recorded, direction remembered, question closed or re-planned) -> alternative investigation -> historical experiment request -> independent verdict -> retained knowledge. No step changes a production parameter; promotion remains with the frozen protocol and the 16 prospective weeks.

Reading a state never mutates it. Terminal states are append-only in the stores that hold them.
