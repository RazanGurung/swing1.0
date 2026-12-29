# Rollback

Automatic: `activate-release.sh` restores the previous binary and `web/dist` as a pair and restarts once if the restart, health, readiness, authentication,
route or stream check fails. The failed frontend is kept under `backups/dashboard/<id>/swap/failed-dist`.

Manual: `sh rollback-intelligence-dashboard.sh --release-id <id> [--restart]` puts back the binary and `web/dist` recorded at staging (digest-checked).
Without `--restart` only files change; the restart is refused outside the safe candle window (+35 min to −10 min of a 4h close).

Never restored or modified by a rollback: research data, engines, databases, timers, crontab, Track A. No database backup is ever restored.
A publication written by a newer engine remains readable by the previous reader except for sections it never knew; those show "not published".
