# Universal DOM reset schedule — October 25, 2026

The DOM now has a **RESET ALL · UTC** selector. **WEEKLY · MON** is the default:
profiles and their DOM whale markers start a new period on Monday at 00:00 UTC.
**DAILY** uses 00:00 UTC each day. **MANUAL** disables automatic rollover and
retains the existing per-market archive/reset button.

One server-owned setting applies to every retained market, including paused
profiles, and every browser. It persists in `data/dom-profiles/reset-policy.json`.
Changing the setting preserves current history and takes effect at the next
applicable boundary. The first upgrade creates the weekly setting without
immediately clearing existing sessions. The feature activates after restarting
the launcher and refreshing the browser. No stop or restart command was sent to
the operator. At the final check port 5001 had no listener and PID 82827 had
exited; its exit cause was not established. Start the normal launcher to activate.

## Integrity and ownership

Scheduled rollover reuses the manual reset's commit locks and durable archive:
write the old profile to `archive/`, write the new checkpoint, then publish the
new generation. Disk failure retains the prior profile and permits a later
retry. Existing disk/record limits remain enforced. Concurrent rollover attempts
recheck the current generation, so one boundary produces one replacement.

The first trade batch or profile read after a boundary verifies rollover before
using the profile. The existing five-second checkpoint worker also handles quiet
and unloaded profiles without adding subscriptions or exchange requests.
After an offline interval covering several periods, only the current period is
created; empty intervening periods are not manufactured. Outage gaps that extend
into the current period remain visible, and a backwards clock cannot reset an
already newer generation.

A rollover frame is a full snapshot. A durable pending-full flag also preserves
that first full trade frame when the quiet-period worker reset first or the
server restarted before the next trade. This lets the browser clear the old
markers before ingesting the first new-period whale. Browsers retain generation high-water
marks independently of their small profile-body cache. A new generation clears
DOM trade activity and whale state even if the old profile body was evicted.
Subsequent delayed prints earlier than the new profile's `startedAt` cannot
recreate old whale markers or responses. The normal rolling flow measurements
retain their existing purpose and windows.

The selector uses revision-checked writes. A stale tab receives a conflict and
reloads the shared setting; stale responses cannot overwrite a newer option.
The control waits for authoritative settings and disables itself during a write.
Changing modes does not issue a manual reset or clear current browser volume.

## API

- `GET /api/dom-profile/reset-policy` returns `{mode, timezone:"UTC", revision, effectiveAt}`.
- `POST /api/dom-profile/reset-policy` takes `{mode:"manual"|"daily"|"weekly", revision}`.
- Profile HTTP responses and trade annotations additionally include `resetPolicy`.
- Invalid requests return 400; stale revisions return 409; persistence failures
  return 503. The mutation uses existing API-token and browser-audit protection.

## Verification

The complete frontend suite passes **1,951 tests / 199 files**. The final complete
Go race suite passes **1,089 test/subtest results**, including **789 top-level tests
across 22 packages**. Vet and the signed production build pass. New coverage
exercises UTC midnight/Monday boundaries, late straddling batches, replay,
manual/daily/weekly transitions, quiet/unloaded markets, missed weeks, restart,
concurrent reset attempts, stale clients, storage failure and reconnect gaps.

The isolated real-browser book run verifies the weekly default, saves daily,
manual and weekly through the selector, and checks that changing modes retains
current history. Separate profile checks verify the shared mode across BTC and
NEAR and its persistence across server restart. The final release acceptance
outcome is retained in the accompanying evidence. The DOM screenshot was
inspected for layout and the new footer control.

The accepted release passes **all seven book/persistence gates**, with **57**
browser checks, **13** checkpoint checks and **10** restart/archive checks.
All **84** gzip/Brotli variants verify. Generated project and Go test caches
were cleared after validation; older raw frontend bundles remain for open-tab
compatibility.

No operator profile reset, trading mutation, or live-process restart was used
for testing. Compact evidence: [DOM_RESET_SCHEDULE_2026-10-25.json](DOM_RESET_SCHEDULE_2026-10-25.json).
Raw logs and screenshots: `/private/tmp/pez-dom-reset-20261025/`.
