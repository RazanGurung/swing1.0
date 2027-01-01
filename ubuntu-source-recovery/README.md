# JEV Ubuntu source recovery

Read-only capture from January 1, 2027. The parent is the published closed-loop branch at 06d6e75. This directory is an integration reference. It does not change installed components or enable any behavior. All files use the inert .source suffix to keep them out of builds, test discovery and service loading. Never run this tree as a release.

## Finding source

MANIFEST.tsv maps Ubuntu paths to sanitized files, including identical aliases. GIT_MATCHES.tsv maps already tracked content to an existing Git revision and path or historical blob. Those matches need no second copy. Use the two maps together for an inventory. Paths are relative to the Ubuntu service account's home except systemd/user and systemd/system, which correspond to the user and system unit directories. The recorded hashes refer to sanitized UTF-8 content with LF line endings.

## Integration order for Claude

1. Preserve the installed correction launcher redirect from correction-shadow-efe62e8/run to correction-shadow-f43e4ce/run. Compare dispatch.py, paired_entry.py, paired_v1.py, pair_route.py, sensitivity.py, census_guard.py, integrity_adapter.py, leverage_review.py and extras.py with the existing experiment executor. Keep paired diagnostics separate from prospective evidence. The paper-ready files are inactive preparation.
2. Compare decision-evaluation/current/publish.py with the new publisher. Preserve the keep-inbox-v1 option until all consumers migrate. Reconcile Fusion's launch.sh read access to promotion/requests with the branch's economics and execution permissions. Keep the sandbox and pre-decision timing.
3. Compare leverage-lab/current recovery, settlement, simlib and launch logic with the depth-paper-v1, depth-evidence-v1 and mark-recovery contracts. Keep evidence classes separate. Compare both promotion readers, including the private correction workspace, with current snapshot limits. Preserve newer schemas and safe_source in economics.
4. Reconcile regime-lab/current warm initialization, replay-lab/current release discovery and scheduled wrappers, jev-lab/history calendar handling, historical-campaign-v1, historical-intelligence-v2 and campaign-export-v2. Historical market values, pinned reference data and study results are intentionally omitted. Restore required references from authorized private storage before any future deployment.
5. Reuse original research modules under jev-lab/research. Preserve capacity guard, locking, unit limits and existing schedules. ops-1231, archived preparations and benchmark helpers are historical references, not an activation instruction. Keep dashboard deployment on port 5001 and retain rollback protection. Do not reactivate obsolete temporary listeners or authorize paper promotion.
6. Use reviewed changes in the integration branch rather than copying whole older modules over newer work. Keep feature flags disabled. This capture has not been tested or deployed.

## Scope and exclusions

Selected JEV source and operational templates only. Excludes databases, market archives, credentials, raw configuration, runtime flags, study outputs, signed approvals, binary releases, logs and generated publications. Host identifiers and sensitive literals are removed or replaced. Existing names referring to local paths are documentation only. Differences from source control are not proof that a file is still active. Recheck the production release before any future activation.

## Supplemental dashboard recovery

The January 1 follow-up recovered the private-dashboard client, connection and startup wrappers, the retired dashboard-green-493692d launcher, routing, fallback and LAN relay sources, and the 6630600 staging audit and verification scripts. All 339 inspected source files inside dashboard-stage-v2/6630600/src matched existing Git history. The wrappers are historical references only. Do not run them, reconfigure Tailscale or restore port 5002. The original process ID, client address and device name were replaced with placeholders. No node state, access keys, live configuration, research data or logs are included.

The active deploy-5001.sh and activate-after-review.sh wrappers were captured earlier. The history calendar lookup deliberately has no embedded price tuples. The committed service templates omit direct environment assignments. Preserve live values through private configuration.
