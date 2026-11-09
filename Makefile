.PHONY: all test vet build run clean clean-caches clean-scanner-cache clean-reports clean-generated-data prune-dist compact fmt tidy lint vendor deps-check deps-verify web-build release mispricing-audit

all: vet test build

# Set PEZ_GO_CACHE=shared to reuse .cache/gocache during development.
# The default remains disposable; clean-caches removes the shared cache.
test:
	node scripts/go-task.mjs test

vet:
	node scripts/go-task.mjs vet

build:
	node scripts/go-task.mjs build

# Bundle the frontend into web/dist via the vendored esbuild (offline, no network).
# The server prefers web/dist/index.html + the hashed /dist bundle when present.
web-build:
	cd web && npm run build

# Production build: bundled frontend + server binary. Use this for deploys so a
# cold reload fetches one cached bundle instead of ~150 raw modules.
release: web-build build

run: release
	PORT=5001 ./hyperliquid-server

clean:
	rm -f hyperliquid-server
	rm -rf web/dist
	rm -rf .cache/gocache
	@rmdir .cache 2>/dev/null || true

# Post-edit disposable leftovers. Does not touch the live snapshot, web/dist,
# node_modules, vendor, or the running server binary.
clean-caches:
	rm -rf web/node_modules/.vite
	rm -rf web/node_modules/.vite-temp
	rm -rf node_modules/.vite
	rm -rf node_modules/.vite-temp
	rm -f /tmp/pez-vitest-localstorage-*
	find . -name .DS_Store -delete
	rm -rf .cache
	rm -rf /tmp/pez-opera-smoke
	find cmd internal pkg scripts web/src -type d -name __pycache__ -prune -exec rm -rf {} +

# Disposable downloads for the explicitly invoked historical backtest.
# Live scanner/chart history and saved validation reports are separate.
clean-scanner-cache:
	rm -rf scripts/scanner_validation/data
	rm -rf scripts/scanner_validation/__pycache__
	rm -rf data/backtest_cache

# Raw validation output is disposable; documented summaries stay in docs/.
clean-reports:
	rm -rf performance-results
	rm -rf scripts/cvd_validation/reports

# Explicit cleanup of saved test data, with production persistence untouched.
clean-generated-data: clean-caches clean-scanner-cache clean-reports

# Explicitly discard previous builds before archiving. Refresh older open tabs.
# Normal release publication retains their lazy-loaded assets for compatibility.
prune-dist:
	node scripts/prune_dist.mjs --write

# Keep a runnable release, current compressed assets, dependencies and saved data.
compact: release
	$(MAKE) prune-dist clean-generated-data

fmt:
	go fmt ./...

tidy:
	go mod tidy
	go mod vendor

# Refresh the committed vendor/ tree from go.mod (run after any dependency bump).
vendor:
	go mod vendor

# Verify downloaded module archives, then independently regenerate and compare
# the committed vendor tree. go mod verify alone does not inspect vendor/.
deps-verify:
	go mod verify
	./scripts/verify-vendor.sh

# Report pinned-vs-latest versions for Go + npm, core packages first. Read-only.
deps-check:
	./scripts/deps-check.sh

# Read-only drift check against the active xyz HIP-3 universe (only xyz is
# loaded as markets). The Go registry completeness test binds this fixture to
# the exact runtime session registry.
mispricing-audit:
	./scripts/audit-mispricing-universe.sh

lint:
	golangci-lint run ./...
