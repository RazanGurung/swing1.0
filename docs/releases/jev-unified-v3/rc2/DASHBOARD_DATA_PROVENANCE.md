# Dashboard Data Provenance

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

Each page reads a published section through the envelope `{schema_version, generated_at, data}`; section `generated_at` must equal the manifest value, otherwise the service reports degraded and the page shows nothing rather than a mix. Pages state absence explicitly and estimate nothing. The Installed Release page states that the receipt was recorded at activation and was not compared with GitHub.
