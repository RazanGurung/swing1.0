# News-feed edge-case repair — October 8, 2026

Repaired publisher retry timing and conditional-feed cache acceptance. The live
check also exposed an existing EIA XML encoding failure, which is repaired in
the same release. The final source passes the full Go race suite, static checks,
signature verification and the isolated browser smoke. Port 5001 was left
running; its existing process requires a launcher restart to use these backend
changes.

## Findings and behavior

| Finding | Before | Repaired behavior |
|---|---|---|
| Publisher retry deadline discarded | HTTP 429 with a five-minute Retry-After, as seconds or an HTTP date, scheduled another read after one minute. | HTTP 429/503 retains the publisher deadline. The later of that deadline and local exponential backoff controls only that feed. Delta-seconds start at response receipt. |
| Rejected feed poisoned validators | A 200 response saved ETag/Last-Modified before a truncated, oversized or unreadable body failed. The next conditional request could return 304 for content never accepted. | Validators change only after the complete bounded body parses successfully. Rejected bodies preserve accepted validators; successful 200 responses can replace or clear them; 304 retains the accepted representation. |
| EIA declared Latin-1 XML | Both EIA endpoints failed with `Decoder.CharsetReader is nil` for ISO-8859-1. | Bounded Latin-1 decoding supports RSS and Atom, preserving actual non-ASCII characters. ASCII declarations are checked; UTF-8 remains supported. Unknown encodings and malformed XML fail without committing validators. |

Local failure backoff remains 1, 2, 4… minutes, capped at 30 minutes. Publisher
retry instructions are bounded at 24 hours, with the cap applied before integer
conversion/multiplication. Invalid or past headers cannot weaken local backoff;
very large parseable integers cannot overflow into immediate retries. Success
and 304 reset failure state. Healthy publishers continue during another feed's
cooldown. No decoder dependency or provider credential was added.

HTTP bodies retain the two-MiB limit. Latin-1 conversion remains bounded and
does not silently guess unsupported encodings. The public API fields and error
wording are unchanged. Scanner factor weights, numeric scoring, wallet rules and
source freshness policies are unchanged.

## Verification

| Check | Result |
|---|---|
| Final full Go race suite | 669 top-level tests passed across 21 test-bearing packages; no failed tests |
| Go vet | Passed on final source |
| Maintained news regressions | Seven new functions, 35 subcases plus the malformed-version recovery case; seconds/date/invalid/overflow/cap headers, 429/503, feed isolation/reset, body read/size/parse failures, RSS/Atom/304 validator transitions and eight charset cases |
| Production build | `make release` for frontend/backend, then final `make build` after the encoding repair; strict signature verification passed |
| Final DevTools smoke | 20/20 checks passed, 17 samples, 0 page exceptions; actual hidden-tab evaluation and resume passed |
| Scanner candle recovery | Peak 40/40; final sampled coverage 40/40. Unverified sources remain provisional rather than eligible. |
| Actual wallet detail | BTC, partial, 5/8 sampled wallets verified, 2 signed quantity previews; net-derived direction and coverage checks passed |
| EIA live parser | Both public EIA feeds have successful reads and nonzero parsed item counts in the final rebuilt runtime |

Skipped tests: TestExportSigningParity.
The frontend and Python suites were not rerun for this backend-only repair;
the previous wallet audit's 1,668 frontend and 84 Python passes remain dated
evidence. The frontend was rebuilt with the same entry `main-HYHTFHAM.js` and
stylesheet `styles-RSU76QPI.css`; scanner diagnostics remain
`2026-10-08-wallet-audit`.

The browser was headless Opera 136 via Chromium DevTools, reporting
Chrome/152.0.7977.134 with OPR in its user agent. This is not a fresh Stable
Google Chrome update or a rerun of the earlier Chrome 155 diagnostic.
The smoke used isolated port 5002/CDP 9223, a copied public candle cache and
watchlist hints, without copied keys or bot state. No trading actions were made.

## Initial smoke and recovery

The first cold smoke passed 19/20, failing the 90% verified-source
recovery gate at 33/40 final sources. It used a reduced 250-weight/minute warm
budget while the operator server was active. Score, ranking, wallet, visible
candle and background checks passed; missing proofs correctly stayed
provisional. The result is retained as a failed acceptance run, not relabeled
as a pass. A second run on the final binary at 400 weight/minute also passed
19/20, with 32/40 final sources and the same recovery-gate failure.
The final retest used the full restored 929-series public snapshot and the normal
800-weight/minute budget, confirmed from its startup log, and passed all
20 gates. Operator configuration was not changed. These results
show sensitivity of full-cache recovery to test budget and proof age; they do
not guarantee a three-minute recovery at reduced budgets.

## Final live provider evidence

- U.S. EIA: last success `2026-10-08T19:52:35.220094Z`, 14 parsed items; current error `none reported`.
- U.S. EIA Press: last success `2026-10-08T19:52:35.343006Z`, 12 parsed items; current error `none reported`.

External publishers may still return 429 or fail transiently; honoring their
deadlines and retaining accepted content does not guarantee source availability.
Correct parsing and scanner consistency do not establish predictive trading
accuracy. The earlier port 5001 check found conservative SKHY proof expiry and
recovery; no weakening of that freshness policy was needed.

## Cleanup and activation

Owned port 5002 and browser/profile processes are stopped after verification.
Temporary runtime copies, downloaded feed XML, raw reports and staging are
removed; maintained regression coverage and the rebuilt release remain.
Original source, verified against its pre-edit SHA-256, is preserved outside
the codebase at `/private/tmp/pez-news-http-before-repair-20261008.zip`.

Restart the normal launcher once to activate the rebuilt backend on port 5001.
Its running process was deliberately not interrupted during trading-dashboard
use. No runtime activation on port 5001 is claimed by this isolated test.

Final backend SHA-256: `c8958a42da854b11fbde258f06cf8c8bf628aa6c1d588f5107141262754c6ed2`.
