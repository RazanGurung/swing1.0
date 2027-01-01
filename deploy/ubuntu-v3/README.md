# Ubuntu source reconciliation for V3

Review branch based on 86ff5cd. This addendum supersedes RC1 handoff assumptions for the items below. No build, test, migration, restart or activation has been performed.

## What belongs in the candidate

- sources.tsv maps 138 selected Ubuntu paths to release source. The digest belongs to the normalized recovery input before portability edits. File reads matched the recovery hashes after normalizing line endings, home, account and the private collector address. These hashes do not certify the edited candidate or runtime behavior.
- reference-only.tsv indexes the other 240 manifest paths under ubuntu-source-recovery at 62d0b94ad03643cdef72506082645c81dafa8741. Preserve that Git ref and its GIT_MATCHES.tsv for previously tracked aliases. Never overlay that archive on a release. The index is provenance, not a conclusion that every historical script has a current consumer.
- home/ is a selective deployment overlay. Keep the account layout and existing state. Never mirror or delete the destination. Keep the independent Track B and analytical registry units under research/ubuntu/track-b-validation and research/ubuntu/jev-lab/registry-ops. Install the slice from home/jev-capacity into the user unit directory only after review. Reconcile units by name with the existing installers. Never enable duplicate timers or reactivate completed experiments.
- The user units use %h. The system templates require replacement of the account and home placeholders with reviewed local values. Supply JEV_24H_URL through the private user file ~/.config/jev/perps.env (0600) before enabling the collector. Do not commit its contents. Preserve the existing dashboard on 5001, authentication, tunnel and rollback pair. Keep 5002 retired.
- Preserve the correction-shadow-efe62e8 tick redirect to correction-shadow-f43e4ce. Its src/ dependencies must be staged from the selected release with explicit compatibility review. Keep the private sandbox, scratch, locks and read-only shared inputs separate. Never install the legacy promotion database module over the candidate. Keep paper authorization and automatic promotion disabled.
- Both worker digests in leverage recovery match the respective depth-repair-1228 and depth-paper-v1 sources read on Ubuntu. Only depth-paper-v1 is the current producer. Replay uses the same 124892 cutoff and baseline-abe34a3- prefix as the deployed wrapper. Keep this historical identity independent of the new release revision.
- Economics retains the newer safe_source adapter with the Ubuntu CLI set-mode refusal, tick mode check and proposal refusal. Do not treat the generic economics mode-change documentation as applicable to this release. Keep evidence and private regime/calendar references outside Git.

## Consolidation gates

Review this delta against RC1. Preserve master history and the independent main README commit through a reviewed integration branch with both histories. Resolve the README explicitly. Do not force push, merge historical feature branches again or merge the recovery archive. Freeze the resulting revision before packaging and record actual artifact digests later.

After the freeze, rehearse migrations on isolated copies, including the separate promotion sandbox. See ../../docs/releases/jev-unified-v3/MIGRATION_PLAN.md. Obtain an independent backup of the current V2 pair and all state. Require rollback rehearsal for rehabilitation, writer isolation, publisher compatibility, shared guard and unit scheduling review, and authenticated dashboard verification before activation. No verified release or deployment is claimed.
