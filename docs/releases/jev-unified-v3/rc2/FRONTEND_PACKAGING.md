# Frontend Packaging

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

`web/dist` is a generated artifact and is not in Git. `deploy/package_release.py package` exports the revision with `git archive`, requires Node 22.x, runs `npm ci --ignore-scripts` and `node build.mjs`, cross-compiles the server and `research-compat` for linux/amd64, and writes `manifest/build-manifest.json` plus `manifest/IDENTITY`. `verify` rechecks digests, source digests and forbidden files. The server needs no Node or Go toolchain.

Browser cache: `/dist/` and `/assets/` are immutable for one year, so error responses on those paths are forced to `no-store` (cmd/server/cachewriter.go). After a deployment an old tab may request a removed hashed chunk; `web/src/chunk-recovery.js` reloads once (guarded for 60 s) and never touches localStorage or authentication. Older hashed assets are preserved by the build script.
