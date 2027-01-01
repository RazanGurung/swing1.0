"""Release-pinned, historical feature reference. No archive access during scheduled ticks.

Recovered from the deployed regime engine (reference copy in the Ubuntu source-recovery branch) and generalised in ONE way: the deployed file switched the reference on by comparing the engine's root
with a fixed production path; this version switches it on only when a `reference.json` sits beside this module. With no such file the engine classifies exactly as it did before this module existed.

The reference itself (`reference.json`) is GENERATED historical data: it is not source, it is not in this repository, and it must be restored from authorised private storage. It is checked against the
pinned digest below before use; a different file is refused, never trusted. `initialize.py` and `check_reference.py` on the server (one-off calibration and an equivalence check) are reference copies
only and are not ported."""
import json
from pathlib import Path

import configuration as C
from classify import classify_series

SHA = "c1de27ff9a32c67ae38dbb9400148c019a9d4ea1f18012a647e3182d1854efd6"
REFERENCE = Path(__file__).with_name("reference.json")


def present():
    return REFERENCE.is_file()


def read():
    raw = REFERENCE.read_bytes()
    if C.sha(raw) != SHA:
        raise ValueError("regime reference checksum mismatch")
    return json.loads(raw)


def classify(asset, bars, params, paths, now):
    """The classification of one asset's bars. Uses the pinned reference only when it is present AND this is the series it was built for; otherwise identical to classify_series."""
    if not present():
        return classify_series(bars, params)
    ref = read()
    meta = ref["assets"][asset]
    if bars[0]["open_ms"] != meta["end"]:
        raise ValueError("live series boundary moved; review pinned reference")
    values = meta["volatility"][str(params.trend_window)]
    if now < ref["available"]:
        return classify_series(bars, params)
    return classify_series(bars, params, reference=(meta["cutover"], ref["available"], values))
