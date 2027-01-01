# Ubuntu source reconciliation (authoritative summary)

Detailed comparison: `docs/unified-v3/closed-loop-integration/UBUNTU_SOURCE_RECONCILIATION.md` (with the 62d0b94 addendum). The recovery branch stays a reference archive; nothing was copied wholesale.

| Component | Status | Note |
|---|---|---|
| Fusion launcher (read-only rule for `runtime/promotion/requests`, economics rule, Landlock) | INCLUDED_IN_RELEASE | diff against the recovered launcher shows equivalence after reconciliation; deviation: none |
| Fusion pre-decision risk and execution consultation, timing repairs, identity rules, shadow portfolios, frozen benchmark, promotion receiver | INCLUDED_IN_RELEASE | `fusion_predecision.py`, `pre/` preserved; deployed `abe34a3-pre1` |
| Decision Evaluation legacy inbox and `keep-inbox-v1` marker | INCLUDED_IN_RELEASE | the marker publishes inbox version 1 ONLY; `inbox()` does not emit both formats; existing `revision_counts` kept |
| Leverage settlement recovery, recovery hook, empty-example quarantine, independent counting | INCLUDED_IN_RELEASE | 20x ceiling and eligibility restrictions unchanged |
| Pinned depth-worker digests (active `928f761b...20f53e2d`, earlier `d206d312...8985b`) | REQUIRES_UBUNTU_VERIFICATION | the deployed files are required; digests are preserved, never replaced |
| Regime historical initialisation and private reference loader | INCLUDED_IN_RELEASE + PRIVATE_RUNTIME_CONFIGURATION | reference excluded from Git |
| Historical calendar reference loader | INCLUDED_IN_RELEASE + PRIVATE_RUNTIME_CONFIGURATION | PRIVATE_RUNTIME_REQUIREMENTS.md |
| Replay `check_live`, `compare_live`, `frozen_check`, `run`, `scheduled.sh` | INCLUDED_IN_RELEASE | interfaces checked by reading; `scheduled.sh` keeps production constants `124892` and `baseline-abe34a3-`: REQUIRES_UBUNTU_VERIFICATION |
| Paired Central-vs-Fusion workspace | SUPERSEDED_WITH_EQUIVALENT | `promotionlab/evolution/paired.py` consumes the claim hook; the private workspace is not required |
| Capacity guard, slices, Ollama protection, Tailscale/LAN | EXTERNAL_MANAGED_DEPENDENCY / PRIVATE_RUNTIME_CONFIGURATION | unchanged |
| Promotion, replay, economics, exporter units | REQUIRES_UBUNTU_VERIFICATION | recovered archive holds the reference copies |
| Rehabilitation source | MISSING from the recovery (by design) | the repository source is authoritative; deployed `1.0.0-ea87b4f90820` lacks `feedback.py` |
