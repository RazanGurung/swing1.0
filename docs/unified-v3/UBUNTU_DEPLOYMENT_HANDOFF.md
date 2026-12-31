# Ubuntu deployment handoff (nothing deployed)

Branch release/jev-unified-intelligence-v3 from release/jev-unified-intelligence-v2 (493692d). Frontend-only change (nav.js and tests); no Go, API, auth or systemd changes. Use the existing V2 coordinated binary/frontend activation with automatic rollback. Port 5001 only. Rollback: activate the V2 release 493692d.
