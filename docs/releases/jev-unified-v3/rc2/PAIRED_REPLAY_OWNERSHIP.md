# Paired Replay Ownership

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

Owner file `paired_replay.owner` with LEGACY_PRIVATE (default), INTEGRATED, DISABLED. Both implementations read the same file. A missing file means LEGACY_PRIVATE; an unreadable or unknown value means DISABLED for both, so an invalid setting cannot enable both. The release installation never writes the file, so the working legacy owner is preserved. Transition plan: after verification, Codex stops the legacy `paired` task, sets INTEGRATED, and confirms that a single set of paired results is produced. No automatic transfer.
