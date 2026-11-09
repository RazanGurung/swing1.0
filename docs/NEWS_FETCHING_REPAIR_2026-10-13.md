# News fetching repair — October 13, 2026

A targeted repair was useful. CryptoSlate's live source-health error is HTTP
429, and its public RSS response advertises `Cache-Control: max-age=3600`.
The existing failure backoff works, but successful feeds were revalidated every
20 seconds regardless of publisher freshness. Avoidable polling can contribute
to request pressure; this does not establish CryptoSlate's exact rate policy or
guarantee that every 429 will disappear.

## Changes

- Accepted direct RSS/Atom responses now schedule each source's next poll from
  `Cache-Control`/`Expires`, accounting for `Date`, `Age` and request transit time.
  The additional freshness pause is capped at **five minutes**, rather than
  deferring a live news source for the full hour advertised by CryptoSlate.
  The shared 20-second scheduler determines the actual next eligible tick.
- A 304 retains omitted accepted cache policy and applies supplied updates.
  A new 200 replaces the old policy. Missing, invalid, conflicting, `no-cache`
  or `no-store` hints retain the normal cadence. Duplicate freshness/age fields
  conservatively avoid a pause. Other providers keep their own schedules.
- RSS and Atom roots are explicitly validated. Previously a well-formed HTML
  error page or unrelated XML could be accepted as an empty successful feed and
  commit validators. They now fail without replacing accepted validators or
  polling policy. Valid empty RSS/Atom feeds and supported character encodings
  remain accepted.
- Freshness and retry deadlines use wall-clock time so laptop sleep counts
  toward expiry. Failure backoff still grows from one minute to thirty minutes;
  `Retry-After` for 429/503 can extend it, bounded to 24 hours. Freshness scheduling
  does not shorten that retry deadline or clear source errors without success.

The freshness calculation follows the explicit lifetime, conservative age and
conflicting-field rules in [RFC 9111, sections 4.2.1–4.2.3](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.2.1).
The five-minute polling cap is an application policy. This is not a general
HTTP-response cache: accepted news items continue through the existing bounded
classification, retention and publication path.

## Verification

Before repair, new regressions fail for repeated fresh-feed polling and both
HTML/XML error-body acceptance. They pass afterward. Added coverage in the
existing HTTP news test file includes 27 freshness/age/header cases, source
isolation and expiry, 200/304 policy transitions, malformed-body preservation,
and unchanged retry/recovery behavior. No new test file or dependency was added.

The final complete Go race suite passes **749 top-level tests / 22 packages**;
only the optional signing exporter skips. Go vet passes. An earlier race run
passes 748 tests with an unchanged clock-sensitive hydration test skipped within
its existing four-hour-boundary guard; the final run passes that test after the
guard expires. A focused sandbox attempt could not bind an existing httptest
listener; its permitted repeat passes.

Offline `make compact` rebuilds the smaller signed release and leaves no stale
hashed assets or generated project caches. All 42 frontend release assets still
match the earlier accepted hashes, and all 84 compressed variants decode
exactly. Browser application code and news scoring weights are unchanged.

Fresh rebuilt-release smoke on isolated port 5002 passes all five recovery
gates and eight recovery checks. Captured source health shows ten built-in
publishers healthy; CryptoSlate's initial request returns 429 and remains in
backoff during the short observation. Cached publishers avoid redundant
revalidation while Google News continues providing ticker-specific results.
This observation validates isolation and recovery, not a sustained reduction
in CryptoSlate's rate limits under the new deployment.

During the repair, port 5001 remained on the previous process image. Its requests
shared the same network with the isolated probe, so that short probe could not
establish the future rate-limit incidence after deployment.

## Operator follow-up and final cleanup

The operator subsequently restarted on port 5001. The read-only check returned
healthy/ready, a connected Hyperliquid market socket, one browser market client,
and all 281 requested Bybit liquidation topics subscribed with zero rejected.
All news providers currently reported healthy. CryptoSlate recorded eight
successful and six not-modified fetches with **zero errors** over approximately
65 minutes of uptime. Its latest observed attempt was `2026-10-13T18:03:03Z`,
while other providers continued fetching through approximately `18:07:03Z`.
This is consistent with independent publisher-freshness scheduling.

Other providers had isolated historical failures (five Federal Reserve, one EIA)
and were healthy at the check. The session snapshot does not guarantee future
availability or prove overnight/funded-execution behavior.

The final cleanup removes regenerated Finder metadata and any disposable
caches/reports. Current release/source/dependency fingerprints and saved-data
file presence are checked across cleanup. No application code changed and no
rebuild or server restart was needed for this documentation/metadata step.

[Compact evidence](NEWS_FETCHING_EVIDENCE_2026-10-13.json) retains the observed
provider error/response headers, regression failures, final test summaries,
source/release hashes and live observations. Raw reports, downloaded feed data,
temporary source copies and Go caches were removed after preserving evidence.
The existing saved market/account/profile data and dependencies were retained.
