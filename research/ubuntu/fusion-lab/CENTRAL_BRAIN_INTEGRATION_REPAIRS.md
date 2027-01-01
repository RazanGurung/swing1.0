# Central Brain integration repairs — acceptance report

Branch `feature/jev-autonomous-central-brain`. Local only: nothing pushed, merged, deployed, or run on Ubuntu; Track A, production databases, the active Fusion policy, Central, the sealed holdout (slot 123894) and the frozen protocol are untouched. Every learning path is **off by default** (`brain_learning_enabled`, `brain_challenger_bridge_enabled`, reasoning `enabled=false`) and **shadow-only** when on.

Companion documents: `PROVIDER_STATE_FRESHNESS.md`, `SPECIALIST_OUTCOME_RECONCILIATION.md`, `REJECTED_DECISION_LEARNING.md`, `SKILL_EVIDENCE_ELIGIBILITY.md`, `REASONING_PROVIDER_CONTRACT.md`, `CENTRAL_BRAIN_UBUNTU_HANDOFF.md`.

## Commits (this repair phase)

| commit | content |
|---|---|
| `ba7ab6d` | Provider contract v2: fresh observations, idempotent inference, sequential admission, spool integrity |
| `2db3b86` | Resolver for Central's directional outcome, specialist reconciliation, backlog (m007) |
| `5e30a37` | Decision-quality matrix, rejection investigations, hindsight safeguards, specialist findings, duplication check |
| `8056874` | Failed-correction investigation (m008), published `brain*.json` documents |
| (this commit) | Documentation |

Earlier on the branch: `402e711`, `83aee43`, `866adfe`, `147c9c0` (reasoning layer, reflection, accountability, skills, experience, abstention skills, bridge).

## Test results (all synthetic, run locally)

Fusion `test.py`: **416 tests, OK** (one run failed on a test that hard-coded migration version 7; it now checks against the migration list, and the full suite was re-run clean). Replay-lab 142 OK. Promotion-lab 255 OK. Static safety (`test_publish_safety`, 17) OK: no engine module imports a network, subprocess or file-writing capability; those live in `reasoning_providers/`.

## Status by requirement

Vocabulary: `COMPLETE_AND_TESTED`, `IMPLEMENTED_AWAITING_REAL_EVIDENCE`, `PARTIALLY_IMPLEMENTED`, `BLOCKED`, `NOT_IMPLEMENTED`. "Tested" means synthetic fixtures; nothing is verified against real Ubuntu data.

| # | requirement | status | note |
|---|---|---|---|
| 1 | Fresh, unique provider observations | IMPLEMENTED_AWAITING_REAL_EVIDENCE | tested against the reference runner only |
| 1 | Idempotent inference, honest crash window | IMPLEMENTED_AWAITING_REAL_EVIDENCE | at-most-one recorded result; at-least-once execution in the crash window |
| 1 | Sequential admission, one resident model, confirmed release, orphan release | IMPLEMENTED_AWAITING_REAL_EVIDENCE | real memory and `resident` not observed |
| 1 | Spool integrity and bounded retention | COMPLETE_AND_TESTED | |
| 1 | Codex conformance procedure | COMPLETE_AND_TESTED (procedure) | 12 checks; the run on Ubuntu is Codex's |
| 2 | Shared read-only outcome resolver | COMPLETE_AND_TESTED | directional only |
| 3 | Specialist accountability for every eligible specialist | COMPLETE_AND_TESTED | partitioned by name, not model version |
| 4 | Automatic, bounded, idempotent, resumable reconciliation; backlog in health | COMPLETE_AND_TESTED | |
| 5 | Learning from rejected decisions, quality vs luck, hindsight safeguards | COMPLETE_AND_TESTED | synthetic evidence |
| 6 | Failed-skill investigation, materially different alternative, incumbent retention | COMPLETE_AND_TESTED | accepted→challenger shown to `accepted_unstarted` only |
| 6 | Cross-asset harm detection | NOT_IMPLEMENTED | |
| 7 | LLM deliberation (sequential, three models, propose/challenge/synthesize only) | PARTIALLY_IMPLEMENTED | layer and gate exist; **not scheduled, no learning step calls it**, never run on real Ollama |
| 7 | Learning continues with no LLM | COMPLETE_AND_TESTED | |
| 8 | Evidence integrity (one opportunity = one observation) | COMPLETE_AND_TESTED | |
| 9 | Dashboard data documents (`brain.json`, `brain_specialists.json`, `brain_investigations.json`, explicit unavailable states) | COMPLETE_AND_TESTED | |
| 9 | Dashboard pages (Go routes, `nav.js`, `pages.js`) | NOT_IMPLEMENTED | data only; no frontend |
| 10 | Production-shaped fixture: 52 decisions, 0 trades, 34 alternatives, 6 specialists → 204 assessments for 34 opportunities, then automatic repair | COMPLETE_AND_TESTED | `test_brain_reconciliation` |
| 10 | The full list of 18 end-to-end scenarios | PARTIALLY_IMPLEMENTED | covered across the test files above, not as a one-to-one checklist; I did not build or verify a mapping for each of the 18 |
| 11 | Restrictions respected | COMPLETE_AND_TESTED | migrations m006–m008 additive, versioned, idempotent, append-only |
| 12 | Blind-verification readiness | COMPLETE_AND_TESTED (by absence) | no hidden fixtures requested; no expected values hard-coded in production code |

## The twelve questions

1. **Can JEV learn with zero completed trades?** Yes, in synthetic tests: reflections, specialist outcomes and `ABSTAINED` skills are produced from rejected opportunities alone. Not shown on real data.
2. **Does every eligible specialist receive feedback regardless of Fusion's action?** Yes where Central has scored the slot; otherwise the opportunity is `PENDING_EVIDENCE` and retried, or `INCOMPATIBLE` with the reason. Partitioned by specialist name, not model version.
3. **Can it recover missing feedback without humans?** Yes: bounded, idempotent reconciliation with backoff (1 h doubling to 24 h) repairs decisions as Central scores them. A slot Central's evaluators never agree on stays pending forever, visibly.
4. **Can it investigate both kinds of abstention?** Yes: rejected-profitable and avoided-loss both go through the same gate and the single predeclared comparator; inconclusive rejections are recovery cases.
5. **Can it discover weaknesses without templates?** In synthetic populations it found weaknesses and strengths nobody described, and refused when there was no signal. The feature vocabulary is a closed, human-defined set; the *conditions* are discovered.
6. **Can it investigate an unsuccessful correction and try something materially different?** Yes: at most two alternatives, then retain the incumbent. Shown through to an accepted-unstarted proposal; the full shadow-challenger run was not exercised here.
7. **Can useful findings become independently validated skills?** To `VALIDATED_SHADOW`, validated once on later data. Never beyond; adoption requires the frozen promotion protocol.
8. **Can three LLMs run sequentially without stale resource information?** The design and tests say yes (fresh observations, lease, final memory check) **against the reference runner**. It has not been verified with real Ollama and real memory.
9. **Can learning continue without any LLM?** Yes (tested): every learning module is deterministic and imports no reasoning module.
10. **What still requires human intervention?** Enabling any flag; the Ubuntu conformance run and deployment (Codex); any promotion; resolving `INCOMPATIBLE` mappings; the dashboard frontend; scheduling LLM deliberation.
11. **What has been demonstrated with real evidence?** Nothing from this branch. The audit snapshot numbers are used only as test fixtures.
12. **What is verified only through synthetic tests?** Everything above, including all provider behaviour (reference runner), reconciliation, investigations, skill discovery and validation, and the failed-correction path.

## Known limitations (do not read as complete)

Dashboard pages not built. Specialist model version not recorded in Fusion's decision inputs. Cross-asset harm not detected. LLM deliberation not scheduled. Non-directional engines (regime, weighting, risk, execution) get no directional score. Reflections of rejected decisions carry no `outcome_up` themselves. Adoption and rollback counts are `not_measured`. No claim is made that JEV is more intelligent or more profitable.
