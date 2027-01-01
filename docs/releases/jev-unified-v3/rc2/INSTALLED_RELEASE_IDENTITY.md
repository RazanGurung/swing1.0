# Installed Release Identity

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

On reaching ACTIVE a receipt `installed-release.json` (with an envelope manifest, written last) is written under the runtime `release/` directory. It records release, revision, source tree, package identity, binary and index digests, migration receipt, feature flags and the previous release. It is served read-only at `/api/research/release/installed` and shown on the Installed Release page. It never claims equality with GitHub.
