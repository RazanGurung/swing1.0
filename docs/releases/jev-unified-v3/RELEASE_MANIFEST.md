# Release manifest

`deploy/releases/jev-unified-v3.json` (written by hand; `deploy/release_manifest.py` was not run). It fixes what can be fixed in advance (engine and database inventory, migration requirements, contracts, flags, activation and rollback order) and deliberately does not embed its own commit or artifact hashes: these resolve at packaging time into `build-manifest.json`. A future installed-release receipt (not created now) should record revision, source-tree digest, artifact digests, migrated versions and flag states.
