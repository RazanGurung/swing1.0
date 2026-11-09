# Scanner ranking optimization — October 8, 2026

Subsequent release: [sampled wallet positions](WHALE_POSITION_TRACKING_2026-10-08.md) supersedes the revision and build assets below. This report retains the earlier ranking phase’s dated verification; its ordering rules remain active.

This ranking phase changed the live scanner to order rows by input completeness and directional evidence
before opportunity intensity. Previously, a high-intensity neutral, conflicting
or incomplete row could outrank a fully covered directional candidate. Raw `INT`
scores, factor weights, archetype equations and eligibility floors are preserved.
Diagnostics revision: `2026-10-08-evidence-ranking`.

## Ranking and visible behavior

| Priority | Evidence and coverage | Card status |
|---|---|---|
| 4 | Complete core inputs; directional candidate; no detected conflict or risk-only label | CANDIDATE |
| 3 | Complete core inputs; neutral, conflicting or risk-only evidence | WATCH |
| 2 | Incomplete core inputs; otherwise usable directional candidate | PROV |
| 1 | Incomplete core inputs; neutral, conflicting or risk-only evidence | WATCH; coverage remains visible |
| 0 | Active toxic-flow halt | HALTED |

Complete means explicitly ready, nonprovisional coverage with exactly five
required and available input groups and an empty missing-input list. Unknown or
contradictory metadata cannot earn complete status. The groups cover fresh CVD,
7D/30D/90D VWAPs, usable volume-profile levels, valid ATH/ATL range and recently
closed 4h history. Existing freshness and candle-proof rules still apply.

Directional candidates require a finite positive price and LONG/SHORT direction.
Detected opposing evidence, contested confirmation or watch presentation prevents
candidate priority. Funding pressure without qualifying executed liquidations
and estimated resting liquidity pools remain WATCH. A toxic halt takes precedence
over every other status. A measured zero CVD is valid; an absence of optional
whale, news or liquidation events does not automatically mean missing core data.

Within each priority, rows sort by intensity, then daily notional volume, then
ticker. Complete WATCH rows precede provisional directional rows: this is an
explicit preference for known inputs. Watch rows retain their direction and raw
score; the evidence row and tooltip explain their ranking. No row is discarded
solely because of this ranking rule, and no order-execution path was changed.

The live final sample rendered 41 rows: 12 complete directional candidates and
29 complete WATCH rows. NEAR at intensity 86 ranked above ZRO at intensity 91
because NEAR had coherent directional evidence while ZRO was WATCH. This confirms
the ordering rule; it does not establish either market's subsequent performance.

## Verification

| Check | Result |
|---|---|
| Full frontend suite | 178 files / 1,649 tests passed |
| Python scanner/backtest suite | 84 tests passed |
| Scoring parity simulations | 5,000 seeded JavaScript/Python comparisons passed |
| Ranking simulations | 1,000 seeded actual-classifier priority invariants passed |
| New ranking regressions | 10 tests cover ordering, metadata, risk labels, halt precedence, valid zeros, symmetry and mutation |
| Smoke harness | 12 tests passed, including after the risk-label checker refinement |
| Release | `make release` passed; strict backend signature verification passed |
| Isolated live wrapper | All 5 gates passed; exit 0 |
| Live scanner in Stable Chrome 155.0.8059.39 | All 17 checks passed; 0 page exceptions |
| Source recovery | All 41 qualified candle sources verified by the final sample |
| Background/resume | Evaluation continued in a real hidden tab; return and resume events passed |
| Candle proof | HTTP 200, 540 visible BTC 4h rows, valid provenance and no reported proof gap |

Seed `20261008` covers 6,000 combined scoring/ranking scenarios. Unit tests also
exercise comparator ties and permutations, missing/contradictory coverage,
invalid prices, conflicting evidence and measured zeros. These are consistency
and correctness checks; the number of generated cases is not a statistical
sample of real trading outcomes.

The live scanner run was configured for four minutes, with 23 samples
spanning 227.131 seconds between the first and last. Four ranking
gates extend the existing 13 scanner checks. After this accepted run, the risk
checker was refined to accept HALTED for priority-zero risk rows. Its actual
source was replayed against the recorded live cards and explicit HALTED/incorrect
CANDIDATE cases: 11 checks passed and the incorrect label was rejected. The
12-test smoke harness then passed again. Product code was unchanged after live
acceptance.

Chrome came from the official
[Chrome for Testing manifest](https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json); the archive matched its
official MD5. CDP required exact Chrome 155.0.8059.39. Binary SHA-256:
`316795971c05d253320fcc574168aa8ae7782eae9beb540e0595ebbd654ab965`.

The isolated runtime used port 5002 and CDP port 9223, without copied credentials
or bot state. No orders were submitted. The normal operator launcher was not
stopped or restarted by this work. Port 5001 was not listening at the end of
that isolated test. The later operator screenshots reviewed below show the
dashboard at port 5001.

Assets for this earlier ranking phase: `main-SC4SSHZP.js` and `styles-RSU76QPI.css`. Backend source did
not change. The earlier 647-test Go race result belongs to the October 7 repair;
this scanner-only follow-up rebuilt and verified the signed backend but did not
repeat that suite. Previous hashed frontend graphs remain for already-open tabs.

## Operator screenshot review (October 8, 07:18–07:21 PDT)

The user reviewed three operator screenshots and considers scoring to be on the
correct path. The visual assessment agrees for ranking, directional labels and
evidence explanations. Confidence in those behaviors is stronger than confidence
in the exact numeric factor weights. This is a qualitative operator review,
separate from the automated Chrome acceptance above.

| Screenshot | Visible example | Assessment |
|---|---|---|
| 07:18:09 | BTC: 45 INT, NO BIAS / WATCH; negative oscillator and bearish weekly CVD alongside news and buying activity | Activity does not force a directional candidate when the displayed context is inconclusive. XRP, ONDO, ENA and GOLD expose opposing evidence through LONG WATCH / MIXED. |
| 07:19:52 | SKHX: 82 INT, SHORT WATCH; price $1,246.9 below monthly VAL $1,273.9, but opposing Jev BUY pressure at 73% reported conviction | The short setup remains visible while the conflict prevents a CANDIDATE label. The wording asks for a sustained hold below VAL. |
| 07:19:52 | AAVE: 51 INT, CANDIDATE above VVV: 86 INT, WATCH; BRENT: 82 INT, WATCH with funding-only pressure | Rendered priority follows evidence quality before intensity. Funding pressure without qualifying executed liquidations remains positioning risk. |
| 07:21:26 | ZEC: 88 INT, SHORT CANDIDATE / TOP BREAKDOWN; price $1,214.7 below monthly VAL $1,240.4 and 30D VWAP $1,372.1; oscillator −0.721; stored-range position 71% from low | The bearish label is consistent with the displayed recent structure and CVD context. Balanced recent taker flow and Jev HOLD do not show a strong opposing directional signal. |

ZEC remains above its displayed yearly AVWAP ($598.54) and 90D VWAP ($1,001.4).
“Below levels” therefore describes the relevant recent structural references,
rather than every available horizon. The instruction to watch for sustained
trading below those references retains the distinction between a candidate and
confirmed follow-through. No wording or classification was changed by this review.

The screenshots show the operator dashboard at `127.0.0.1:5001` after the earlier
isolated smoke. They do not independently verify core-input freshness, all score
arithmetic, the cause of changes between snapshots or subsequent trade outcomes.
Jev conviction percentages are reported model inputs; this review does not
establish them as empirical win probabilities. Likewise, 88 INT versus 70 INT
has not been shown to imply a better trade outcome. Synchronized full-feed
historical outcome testing remains necessary for numerical calibration.

The three screenshots were reviewed in the conversation; image files are not
copied into the project. This documentation update adds no new test run, rebuild,
browser inspection or production logic change.

## Accuracy limits and next evidence needed

`INT` and letter grades express intensity, not win probability. No fitted weights,
return target, stop/exit policy or calibrated prediction model was introduced.
The [repaired seven-market experiment](SCANNER_SIMULATION_VALIDATION_2026-10-08.md)
did not show consistently better outcomes at higher scores. Its candle proxies,
fixed funding/OI assumptions, correlated events and idealized fills cannot
validate the full live eleven-factor scanner.

Outcome optimization still needs synchronized historical price, funding, OI,
CVD, liquidations, whale flow and other relevant inputs; causal entry/exit rules;
execution costs; and an untouched chronological evaluation set. The chosen
priority rules improve how available evidence is presented, with no claim of
maximum predictive accuracy or profitable execution. This bounded smoke does
not establish overnight stability, real sleep/wake or upstream outage recovery.

## Maintained files and cleanup

- `web/src/services/scanner-service.js`: quality assessment and deterministic comparator.
- `web/src/render/scanner.js`: WATCH status, ranking reasons and read-only diagnostics.
- `web/src/services/scanner-source-policy.js`: diagnostic revision.
- `web/src/services/__tests__/scanner-ranking.test.js`: ranking regressions/simulations.
- `web/src/services/__tests__/scanner-service.test.js`: universe-order expectation.
- `scripts/scanner_live_smoke.mjs`: rendered ranking and risk-label gates.

Maintained simulation tests remain in the repository. Temporary browser files,
raw smoke reports, staging helpers and generated Vitest/Python cache are removed
after preserving this summary: 22 owned paths / 601.19 MiB of apparent file
content, mostly temporary files outside the project. Active data, dependencies
and release files remain. The external source backup is 82.25 KiB.
Small original-source backups are kept outside the project in
`/private/tmp/pez-scanner-before-optimization-20261008.zip`.
