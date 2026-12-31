"""File-spool transport for the reasoning provider contract. Plain files only: no socket, no subprocess, so it works inside the engine's network-filtered unit; the runner lives in its own
isolated unit that Codex defines. It lives in this subpackage because file writing is deliberately kept out of the Fusion engine modules (see the static safety tests)."""
import json
import os
import time
from pathlib import Path

from reasoning_contract import RESPONSE_WAIT_S
from reasoning_models import InferenceError, canonical


class SpoolTransport:
    """File-spool transport. The client writes <dir>/requests/<request_id>.json atomically and waits for <dir>/responses/<request_id>.json written atomically by the runner. A
    retransmitted request has the same id and is answered once. Plain files only: no socket, no subprocess, so it fits inside the engine's network-filtered unit; the runner
    lives in its own isolated unit that Codex defines. `sleep` and `clock` are injectable so tests never wait."""

    def __init__(self, directory, *, poll_s=0.5, clock=time.monotonic, sleep=time.sleep):
        self.dir = Path(directory)
        self.poll_s, self.clock, self.sleep = poll_s, clock, sleep
        (self.dir / "requests").mkdir(parents=True, exist_ok=True)
        (self.dir / "responses").mkdir(parents=True, exist_ok=True)

    def _write(self, path, obj):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(canonical(obj), encoding="utf-8")
        os.replace(tmp, path)

    def __call__(self, req):
        rid = req["request_id"]
        reqp, resp = self.dir / "requests" / f"{rid}.json", self.dir / "responses" / f"{rid}.json"
        if not reqp.exists():
            self._write(reqp, req)
        limit = (req.get("limits") or {}).get("timeout_s", 10) + RESPONSE_WAIT_S
        start = self.clock()
        while True:
            if resp.exists():
                try:
                    return json.loads(resp.read_text(encoding="utf-8"))
                except ValueError:
                    pass                                 # a half-visible file cannot happen with os.replace, but a corrupt one is treated as not-yet-answered until the deadline
            if self.clock() - start > limit:
                raise InferenceError("TIMEOUT" if req["op"] == "generate" else "PROVIDER_UNAVAILABLE", "no response from the runner before the deadline")
            self.sleep(self.poll_s)
