# Dependencies

## Shared build and development caches — October 27

`scripts/go-task.mjs` is the build/test/vet owner used by Make and the shared
desktop launcher. It resolves the required toolchain before applying offline
vendor mode, stages and signs the stripped server, then atomically replaces
the executable. A failed compile preserves the previous release. Both desktop
launchers build the frontend and backend and wait for full readiness. `make run`
also builds both components before running the server.

Go caches remain temporary by default. Opt in to a reusable development cache:

```sh
PEZ_GO_CACHE=shared make build
PEZ_GO_CACHE=shared make test
```

`shared` selects `.cache/gocache`; another value selects a path relative to the
project root or an absolute cache path. `make clean-caches`/`make compact` clear
the project cache. An explicit external cache stays under the caller's control.
One paired build measured 60.8 seconds cold and 3.7 seconds warm with identical
signed output. This is a local build measurement, not an application speed claim.

Windows needs Node, the required Go toolchain and npm dependencies installed
for Windows. Platform-native packages copied from macOS are not substitutes.
The shared launcher refuses occupied ports and never uses `taskkill`; use
Ctrl+C in the existing launcher before starting another instance. Native Windows
console acceptance remains separate from the passing cross-build and shared
launcher tests. See [final verification](FINAL_CLEANUP_2026-10-27.md).

How PEZ$ stays independent of GitHub/registry availability and how to check for
new versions of the packages that matter.

For archive preparation, `make compact` builds the current release, prunes old
hashed assets and clears generated caches. Production Go builds omit debugger
symbols/DWARF with `-ldflags="-s -w"`; omit those flags for native debugging.
See the [October 13 cleanup record](COMPACT_CLEANUP_2026-10-13.md).

## October 10 security follow-up

The required toolchain is now **Go 1.26.9**. A fresh source/binary scan found
October 8 advisories in the previous Go 1.26.8 release and `x/net` 0.57.0.
The repair pins `x/net` **0.60.0**, with its required `x/crypto` **0.57.0**,
`x/sys` **0.48.0**, `x/sync` **0.23.0** and `x/text` **0.42.0**. Direct exchange,
signing and npm dependencies are unchanged. See the official
[Go patch release notes](https://go.dev/doc/devel/release#go1.26.9) and
[HTTP/2 race advisory](https://pkg.go.dev/vuln/GO-2026-6617).

Final source and rebuilt-binary scans report **no affected package or symbol
findings**. Both retain only the known module-level
[OpenPGP maintenance warning](https://pkg.go.dev/vuln/GO-2026-5932); the affected
OpenPGP package is absent from the application. Fresh npm audit reports zero
vulnerabilities, module archives verify, and independent vendor regeneration
matches exactly. All 33 official SDK signing comparisons still match after the
update. These are dated scan results, not a guarantee against future advisories.
See [the audit and cleanup record](EDGE_CASE_REPAIR_2026-10-10.md).

## October 3 contract review

The [architecture audit](ARCHITECTURE_AUDIT_2026-10-03.md#dependency-contracts) checks application dependency contracts against local pinned APIs and official documentation, with inventories for all 53 vendored Go modules and 135 npm lock entries. All 85 installed npm entries match the lock and Node engine constraints; offline builds, vet and staticcheck pass. Fresh npm vulnerability checks and independent Go vendor regeneration were blocked by registry/proxy DNS access. Historical clean scans below are dated evidence, not current security certification. Versions were not changed in this audit.

## September 28 repair versions

At that repair, Go **1.26.8** became the required toolchain. Backend dependencies were pinned to `x/net` **0.57.0**, `x/crypto` **0.56.0**, `x/text` **0.41.0**, `gnark-crypto` **0.19.2**, and `quic-go` **0.59.1**; required `x/sys`/`x/sync` versions followed their module constraints. Vendor regeneration, binary scanning and 33 official SDK comparisons passed at that date. The October 10 versions and scan results above supersede this historical baseline.

`make build` resolves the installed required Go toolchain before enforcing offline vendor mode, uses `GOTOOLCHAIN=local` for the compiler invocation, and stops on any build failure. Install the required toolchain once before an offline release. Dependency query failures return nonzero and never claim freshness; npm-outdated's normal exit 1 is accepted only for valid non-error JSON. See [repair validation](ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md).

## Posture

- **Go deps are vendored.** `vendor/` is committed; `go build`/`go test` use it
  automatically (`-mod=vendor`), so builds never fetch from
  GitHub. `go mod verify` checks the downloaded module cache; it does not prove
  the contents of `vendor/`. `make deps-verify` additionally regenerates the
  vendor tree from a clean staged source copy and requires an exact diff match.
- **npm resolution is pinned to the official registry.** `web/.npmrc` selects
  `https://registry.npmjs.org/`, rewrites stale registry hosts, and saves exact
  versions. The lockfile contains no mirror URLs, and both `npm audit` and
  `npm audit --omit=dev` report zero vulnerabilities at the September 11 baseline.
- **Zero-CDN font sovereignty (offline self-hosted).** Google Fonts
  (`fonts.googleapis.com` / `fonts.gstatic.com`) has been completely removed.
  IBM Plex Sans and IBM Plex Mono WOFF2 font files are self-hosted in
  `web/assets/fonts/` and served directly by the Go backend with immutable cache
  headers (`Cache-Control: public, max-age=31536000, immutable`) and registered
  MIME types (`font/woff2`, `font/woff`, `font/ttf`). No external requests are
  made for typography.
- **The Hyperliquid wire layer is first-party.** The `go-hyperliquid` SDK was
  removed (June 2026); its signing core and wire-action types were forked
  in-tree (MIT): `internal/infrastructure/signing/l1action.go` (msgpack action
  hash + EIP-712 phantom-agent signing) and
  `internal/infrastructure/exchange/hlwire.go` (action structs + float wire
  formatting). Byte-level behavior is pinned by recorded goldens in
  `hlwire_golden_test.go` — recorded against SDK v0.36.0 outputs at fork time.
  Do not change wire structs, tags, or field order without re-validating real
  orders against the exchange. Everything still flows through the `Exchange`
  port in `internal/ports/exchange/exchange.go`.
- **Updates are deliberate, not automatic.** Run `make deps-check` on a cadence,
  review, then bump explicitly (procedure below).

## Vendored code

| What | Location |
|------|----------|
| All Go modules | `vendor/` (generated by `go mod vendor`) |

## Core packages to watch closely

| Package | Why it matters |
|---------|----------------|
| `github.com/ethereum/go-ethereum` | ECDSA + EIP-712 signing primitives under the forked signing core. **Primary.** |
| `github.com/vmihailenco/msgpack/v5` | L1 action hashing — encoding details are part of the signature. |
| `lightweight-charts` (npm) | Chart runtime (pinned v5.2.1, bundled into `web/dist`). Compiled with build-time null safety for `barStyleFnMap` in `web/build.mjs`. |
| `esbuild` (npm) | Declared production bundle compiler (v0.28.2) used directly by `web/build.mjs`. |
| `vitest`, `jsdom` (npm) | Dev-only test runner (v4.1.11) and DOM runtime (v30.0.1); pinned exact versions. Fresh audit status is subject to the October 3 limits above. |

`lightweight-charts` is pinned exactly (no semver range) and statically
imported by `web/src/chart/lightweight-chart-core.js`, so the browser runtime
and lockfile cannot drift independently. `web/build.mjs` incorporates a
dedicated `lightweightChartsNullSafetyPlugin` that guards internal
`barStyleFnMap` calls against null bar references during rapid zoom/pan churn
and conflation recalculation, neutralizing upstream `Value is null` exceptions.
Production indicator implementations live in `web/src/chart/`; CVD parity with
the former reference package is pinned by golden values in
`web/src/chart/__tests__/cvd.test.js`.

CCXT is intentionally not a dependency. PEZ needs Hyperliquid-specific candle
subscriptions, `candleSnapshot` caching/repair, HIP-3 dex routing, account-mode
reconciliation, and byte-stable signing. CCXT's normalized multi-exchange
surface would sit above or beside those first-party paths rather than replace
them, while adding a second symbol/timeframe/error model and—in this Go
backend—a separate JavaScript/Python runtime boundary. Reconsider CCXT only if
the product adds a genuine multi-exchange read-only adapter; keep execution and
the canonical Hyperliquid candle path first-party.

The real-browser release smoke has no npm browser-driver dependency.
`scripts/chart_live_smoke.mjs` drives Chrome/Chromium through its built-in Chrome
DevTools Protocol endpoint, using Node's native WebSocket client. CDP on
`127.0.0.1:9222` is the default; if that port is down the harness launches the
configured browser, workspace-managed Chrome for Testing, or installed
Chrome/Chromium before falling back to Opera, with an isolated profile.
It stops browsers it launched on exit.
Safari WebDriver remains an explicit fallback when `PEZ_CDP_URL` is set to an
empty string. Set `PEZ_CDP_NO_LAUNCH=1` to require an already-running debugger,
and `PEZ_BROWSER` to override the binary. Production bundles and the server do
not import any smoke-only code.

```sh
node scripts/chart_live_smoke.mjs
```

Use `PEZ_URL=http://127.0.0.1:<port>` to target a non-default application
listener. `PEZ_CDP_URL` overrides the browser endpoint.

The normal smoke can use an existing browser without a download. The new
`bash scripts/live_smoke.sh diagnostic` mode downloads and verifies the official
latest Stable Chrome for Testing, checks the exact CDP browser version, and
adds profiling and bounded feed diagnostics. `node scripts/setup-chrome.mjs
--check` verifies that the current Stable binary is already installed. Neither
mode changes application npm dependencies or lockfiles. See
[diagnostic usage](DASHBOARD_DIAGNOSTIC_2026-10-07.md).

Lower-risk infra (`gin`, `gorilla/websocket`, `prometheus/client_golang`) is
tracked by `make deps-check` but rarely urgent.

## Checking for new versions

The October 7 dashboard diagnostic refreshed the security checks. Compatible
test dependency updates moved `undici` to 8.11.2 and `source-map-js` to 1.2.2;
the fresh npm audit reports zero vulnerabilities. Independent vendor regeneration
matches exactly. Current Go source and rebuilt-binary scans report no affected
package or symbol findings. Both retain the module-only
[GO-2026-5932 OpenPGP maintenance warning](https://pkg.go.dev/vuln/GO-2026-5932);
the application does not import the affected OpenPGP packages. Raw evidence was removed during the subsequent
[compression cleanup](COMPRESSION_CLEANUP_2026-10-08.md); the dated result summaries
remain in the diagnostic/repair Markdown records.

Chrome for Testing is downloaded from Google's official Stable manifest. On
macOS its testing bundle uses an ad-hoc signature without sealed resources;
setup records that limitation and verifies the archive's official MD5 checksum,
records SHA-256 hashes, and checks the exact binary and CDP versions. It does
not assert Apple developer identity verification.

```sh
make deps-check
```

Runs `go list -mod=readonly -m -u all` (preventing silent failures in vendored
trees) and `npm outdated`, surfacing the core packages first.
A `[vX.Y.Z]` annotation means a newer version exists.

With the wire layer first-party, exchange-side changes (new actions, schema
changes) must be tracked directly from the sources below.

### Upstream watch list

- Hyperliquid API docs (GitBook):
  <https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api>
- Hyperliquid announcements: <https://app.hyperliquid.xyz/announcements>
- Official Python SDK (de-facto source of truth for API behavior):
  <https://github.com/hyperliquid-dex/hyperliquid-python-sdk>
- Account abstraction modes (Standard, Unified Account, Portfolio Margin):
  <https://hyperliquid.gitbook.io/hyperliquid-docs/trading/account-abstraction-modes>
- HIP-3 builder-deployed perpetuals and `perpDexs`/per-dex info contracts:
  <https://hyperliquid.gitbook.io/hyperliquid-docs/hyperliquid-improvement-proposals-hips/hip-3-builder-deployed-perpetuals>

## Update procedure

```sh
# Go: bump one module, re-tidy, re-vendor, test.
go get github.com/ethereum/go-ethereum@vX.Y.Z
make tidy        # runs `go mod tidy` + `go mod vendor`
make deps-verify # verifies module cache, regenerates vendor, requires exact match
make test

# npm (web/): bump, then re-test.
cd web && npm install --save-exact lightweight-charts@X.Y.Z
npm audit --omit=dev && npm audit && npm run test:run
```

For a `lightweight-charts` bump, also run the checklist in
[CHART.md](CHART.md) (zOrder shape, `positionsLine`, conflation historical
`update`, autoSize resize, overlay `Value is null`) and isolated
`scripts/chart_live_smoke.mjs` on `:5002`.

For any **trading/execution-affecting** bump (`go-ethereum`, `msgpack` — both
feed the signing path; the golden tests in
`internal/infrastructure/exchange/hlwire_golden_test.go` must stay green
unchanged), run [LIVE_VALIDATION_RUNBOOK.md](LIVE_VALIDATION_RUNBOOK.md)
before treating it as release-ready.
