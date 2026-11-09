# Durable DOM volume profile — October 10, 2026

Current lifetime update: [October 25 universal UTC resets](DOM_RESET_SCHEDULE_2026-10-25.md)
adds a server-owned weekly/daily/manual schedule, defaulting to Monday 00:00 UTC.
Rollover archives the old profile and clears the corresponding DOM whale markers.
This supersedes the manual-only lifetime descriptions in this historical record.

Latest update: [October 13 historical flash calibration](DOM_FLASH_CALIBRATION_2026-10-13.md)
places both buy and sell whale markers on the right with the profile, confines
taker flashes to the empty lane left of price, and normalizes flash brightness
by historical execution size. The flash now measures a rolling 1.2-second
total, while the durable profile and historical whale identities persist.

Implements the [profile plan](DOM_PROFILE_PLAN_2026-10-10.md) behind the existing
[visual DOM](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md). The right-hand SESSION
view now uses server-owned executed volume at price. Live depth remains left,
dominant history retains 0.65 opacity, and whale marker appearance, thresholds, halo and
browser-session identities remain independent and unchanged.

## October 11 profile-side contrast

At each displayed price bucket, the smaller executed buy/sell side uses 30%
of its palette color's opacity. The dominant side retains its existing
brightness; equal volumes keep both sides equally bright. Dominance compares
actual grouped volume before rounding the split percentage, so even a narrow
imbalance renders the correct side brighter. This applies to SESSION and the
optional recent views. Bar lengths, split proportions, scaling and coverage
dimming retain their existing behavior.

Verification: **56 existing focused tests pass** across DOM ladder, durable
profile rendering and palette suites. Direct renderer inspection confirms buy
dominance, sell dominance, ties and a 49.9/50.1 split rounded to 50%. The production
frontend is rebuilt; refresh the browser to activate.

## Latest visual simplification

The price cell now flashes with the latest executed taker side: bullish for
buy takers lifting asks, bearish for sell takers hitting bids. Resting ask bars
remain bearish and resting bid bars bullish. Confining the flash to the price
spine keeps the two meanings separate and leaves the depth/profile lanes clear.
The 1.2-second fade remains. Brightness still follows recent notional, with
a visible minimum: fresh opacity is `0.18 + 0.20 * tradeIntensity(notional)`
(19.6–38%), multiplied by the remaining fade fraction. The first color-only
release inherited a roughly 4% opacity for a $1,000 print; transport delay
made that effectively invisible. The minimum fixes that contrast issue while
preserving the previous maximum. Older out-of-order prints cannot change a
newer taker color. Whale markers retain their persistent identities and shapes. No extra labels or options are added.

Expanded DOM hover, tap and focus details are removed at the user's request.
Rows, pressure meters, response text and the profile status dot no longer have
expanded native tooltips. The detail panel, event bindings, formatting helpers
and inspection-only recent-growth calculation are removed. The status dot keeps
its appearance as a passive indicator with a concise accessible label.

Bars, colors, whale markers, whole-profile scaling, LEVEL/CUMULATIVE and
SESSION/10s/30s/60s options, archive/reset, price picking, keyboard price
navigation, drag grouping and double-click AUTO reset remain. Side-bar taps
remain inert, so they cannot load a ticket price. Profile collection,
persistence, source calculations and scanner behavior are unchanged.

Verification: **48 focused DOM tests pass**, including a minimum-brightness
assertion for small prints and a $1,000 print arriving 300 ms late. The
production frontend rebuild and strict verification of the unchanged server
signature pass. Current assets are `main-SDTGP447.js` and `styles-N6I7GLDJ.css`;
all **88 gzip/Brotli variants** match their raw assets.

Final isolated live `book` smoke passes **32 DOM assertions** plus five
observations (37 report records), **12 harness tests** and all seven gates,
including profile checkpoint/restart/archive and unchanged artifact hashes.
Actual BTC/NEAR trades display both taker colors only in the price cells.
Computed backgrounds exceed 10% opacity for both sides; inspected live captures
show a bullish buy at 19% and a bearish sell at 13%. These remain transient
flashes, so a still screenshot between trades can show no price background.
Receive-to-DOM p95 is **16.3 ms BTC / 16.2 ms NEAR** over 30 seconds each, with
37 watchlist markets and no browser runtime exceptions or failed HTTP responses.
The first color-only run checked palette/lane correctness; the follow-up adds
computed-opacity verification and captures both colors to catch faint rendering.

Task cleanup removes eight report/screenshot/log/cache paths (306,063 bytes),
preserving all 656 recorded artifact hashes. The runner removes both isolated runtimes; operator data
and the normal app are untouched. The normal `localhost:5001` serves the new
entry asset. Refresh its tab to activate the rebuilt frontend. The backend
executable is unchanged; Go/Python suites are not rerun for this frontend edit.
The original profile-release evidence below remains historical.

### October 11 operator-port verification

Read-only checks of the running `localhost:5001` return healthy/ready, connected
market WebSocket, one market browser client and all 281 requested Bybit topics
acknowledged. The served entry bundle and DOM-containing chunk match the rebuilt
files byte for byte (`main-SDTGP447.js`, `chunk-ELQUETPW.js`); the index references
`styles-N6I7GLDJ.css`. HYPE's profile advances from 15,405 to 15,416 trades between
reads, with fresh coverage and no current pause. Its GAPS status records earlier
collection interruptions rather than a current disconnection.

The supplied operator log shows upstream resets and sleep/wake interruptions,
followed by reconnection and subscription restoration. No browser debugger is
available, and Opera rejects its JavaScript scripting event, so this check
verifies the served build and live collection, not the open tab's rendered
price-cell flashes. The preceding isolated live screenshots remain the visual
evidence. No rebuild, restart, subscription change or profile reset is performed.
Temporary read-only verification files are removed.

## Ownership and lifetime

`internal/infrastructure/domprofile` accumulates validated public trades once
at shared upstream ingress, before downstream browser fan-out. It owns canonical
exchange prices, base buy/sell volume, print counts, last-trade timestamps,
profile ID/generation/revision, session start, durable checkpoint and coverage.
Buy/sell classify the public trade's taker side; this is observed executed volume,
not resting liquidity or a claim that buyers/sellers control future price.

A session starts at collection readiness and continues until an explicit reset.
Coin switches, warm-cache pruning, browser refresh and server restart preserve
its volume. Frontend whale/flash state retains its existing lifetime; restoring
or resetting volume never modifies it. The rollout starts a new collection
boundary rather than importing unverifiable browser-cache history.

The latest accepted browser `profileCoins` intent requests the selected market
and watchlist, capped at 50 and intersected with admitted trade feeds. Collector
leases own trade references only, use the existing 900-slot admission accounting,
and persist beyond the browser's departure. Book/candle references still belong
to their existing owners. On server restart, saved collector intent restores
trade feeds. Other profiles remain PAUSED on disk and load on demand. This is
single-user, last-selected intent; simultaneous tabs do not create separate
profiles or multiply trade volume. A tab's new selection can change collection
ownership for another tab's non-watchlist market.

## Durability and integrity

Version-1 gzip JSON checkpoints live in `data/dom-profiles/`, configurable with
`PEZ_DOM_PROFILE_DIR`. Coin/network hash filenames avoid path traversal. Writes
use a private temporary file, fsync, atomic rename and directory fsync. A worker
attempts checkpoints every five seconds; normal shutdown drains and flushes it.
Replay identities, aggregates and coverage share the checkpoint. Saved intent
is independently atomic. Archive/reset holds the store commit lock, writes the
old complete session to `archive/`, and replaces the current file only after
successful persistence. A stale expected profile ID returns 409.

Identity uses `(time, coin, tid)` in the profile and existing flow/browser paths.
Trades without IDs use hash plus print fingerprint, or tested per-batch
fingerprint occurrence. Without exchange IDs, separate identical no-ID batches
cannot be distinguished reliably. Positive finite prices/sizes, integral exchange
timestamps, recognized B/A sides and numeric range are required by the profile;
invalid prints cannot reserve its identities. Canonical decimal price keys are
independent of display grouping and frontend metadata.

Replay identities retain two minutes of exchange time or at most 12,000 prints,
whichever bounds them first. `replayFloor` identifies the actual protected
boundary. Known identities count once. Unknown prints at/below that boundary
are skipped and flagged as unverified, rather than blindly added. Incoming
frames older than a reset's new session start cannot recreate old volume.

Snapshots contain absolute exact-price records. `_profile` trade annotations
carry absolute changed records with predecessor revision. The browser rejects
older IDs/generations/revisions, validates totals and detects missing revisions.
It obtains a full authoritative snapshot before accepting further deltas after
loss. A five-second visible-panel refresh fetches only metadata when ID/revision
match, including quiet coverage, checkpoint age and collection status. No candle
or volume approximation fills trade-history gaps.

Disconnect, pause/resume, restart/checkpoint uncertainty, storage failure and
unknown prints outside replay coverage remain explicit. Quiet subscribed feeds
advance coverage without requiring prints. Gaps are conservative unverified
intervals, coalesced/bounded to 128; they are not automatically declared repaired
when reconnect delivers a nonempty batch. A crash can lose volume since the last
successful checkpoint. Restart marks that observation boundary as unverified.
Storage failures pause accumulation visibly; successful persistence permits
collection again with a recorded interruption. Capacity preserves existing
records and stops affected collection rather than silently evicting prices.

Limits: 50,000 exact prices per session; 250,000 loaded price/replay records;
256 retained current profiles; 50 collector leases; 64 MiB compressed disk
budget including archives; 32 MiB decompressed per checkpoint. Browser caches
retain eight full profiles and 256 generation/revision high-water marks. Paused
server profiles unload after checkpointing. A representative 50,000-price plus
12,000-identity checkpoint measured 220,265 compressed bytes; actual size depends
on values. These are explicit initial bounds, not automatic archive deletion.

## Display

The right heading is PROFILE; SESSION remains the default mode. All exact
prices are regrouped across the entire retained profile for the chosen spacing.
The largest grouped volume defines a linear scale and POC, with ties choosing
the lower price. Off-screen prices affect both. New absolute records update
existing grouped buckets incrementally; regrouping occurs on zoom/snapshot.
Panning and recentering cannot change the scale. No time decay applies. Recent
10/30/60s options continue to use the independent bounded browser observation
window and its coverage checks.

A quiet status dot retains collection/coverage state without expanded details.
POC remains part of grouping data, with no extra ladder/chart line.
The compact reset button confirms archiving before starting a new session.
Best bid/ask lines remain absent; prices and internal quote metadata remain.

## Verification and release

- Final full frontend: **187 files / 1,748 tests passed**. Focused profile,
  DOM, trade identity and subscription checks passed (74), plus three service
  tests for coalescing, late pre-reset snapshots and failed hydration.
- Final Go race suite passes across **22 test-bearing packages**, including the
  new store and websocket integration. Vet passes. Profile checks cover replay,
  reused tids at different times, invalid inputs, fallback multiplicity, >2,000
  retained prices, pause/reload, quiet coverage, restart, capacity, atomic-write
  failure, traversal rejection, reset/archive, concurrent ingress/save/read,
  conditional hydration and shared trade-only leases.
- Offline `make release` and strict ad-hoc signature verification pass. Release
  entry `main-AEL2OJOJ.js`, stylesheet `styles-PYMH7S5I.css`; active JS graph
  **42 assets / 401 dependency references**, all resolvable. All **88** current
  compressed variants decode exactly. Old raw hashed assets remain for open pages.
  Server SHA-256:
  `0da301876742950aa659a2ea77d121f53cf6543ca4dd1ce0a335a557818ef67c`.
- Isolated `bash scripts/live_smoke.sh book` exits **0**, all seven gates pass:
  12 harness tests, readiness, health, 30 DOM checks, nine profile-checkpoint
  checks, seven profile-restart/archive checks, and unchanged artifact hashes.
- Live BTC and NEAR each ran 30 seconds under the **37-market saved watchlist**.
  Receive-to-DOM p95 was **16.1 ms BTC / 16.6 ms NEAR**, below 50 ms. No browser
  runtime exception or failed HTTP response occurred. One 52 ms browser long
  task was observed in the NEAR run; its DOM p95 still passed.
- Coin switch and browser refresh preserved profile IDs and nondecreasing totals.
  After browser closure, BTC print count grew **80 → 130** and NEAR **134 → 137**
  over seven seconds. Restart restored BTC **130 → 183** and NEAR **137 → 184**,
  retaining IDs, conserving totals and recording the unverified restart interval.
  Reset returned an empty next generation, archived the previous full profile,
  and rejected a second old-ID reset with 409.
- The initial restricted Go invocation could not bind local test listeners;
  the approved complete rerun passed. Tightening legacy flow inputs initially
  exposed timestamp/side-less fixtures; legacy behavior was preserved while the
  durable accumulator keeps strict exchange validation, and all final tests pass.

Raw live reports and screenshots were removed after recording these outcomes.
Task-owned Go/Vite/test caches and temporary edit/validation files were cleaned,
reclaiming approximately 817 MiB of Go cache plus disposable reports. The retained
workspace measures approximately 296 MiB;
production history, saved preferences/keys, vendor, node_modules and raw release
assets remain. The operator's existing port-5001 server was not restarted.
Activate by restarting the normal launcher, then refreshing the browser.

This run validates live data correctness, durability and normal-watchlist paint
performance. It does not establish predictive trading value, funded execution,
a full historical session before collection started, recovery of missing public
trades, or a long-duration 50,000-price performance soak. Previously recorded
recovery/chart/scanner acceptance belongs to the preceding visual release; those
broad live suites were not rerun for this profile-only release.
