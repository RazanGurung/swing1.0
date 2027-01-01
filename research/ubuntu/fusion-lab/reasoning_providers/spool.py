"""File-spool transport for the reasoning provider contract. Plain files only: no socket, no subprocess, so it works inside the engine's network-filtered unit; the runner lives in its own
isolated unit that Codex defines. It lives in this subpackage because file writing is deliberately kept out of the Fusion engine modules (see the static safety tests).

Freshness and integrity rules (contract v2):
  * an OBSERVATION request has a unique id (see reasoning_contract), so an answer left in the spool by an earlier observation can never match it, across restarts and re-used directories;
  * a response is accepted only if it parses, is an object, and carries the id of the request it was written for; anything else is quarantined (renamed *.corrupt, never deleted: evidence)
    and counted, and the wait continues until the deadline, so a half-written or substituted file cannot be mistaken for an answer;
  * every file is published with an atomic rename from a uniquely named temporary file, so two writers never clobber each other's partial write;
  * a request whose `meta.expires_ms` has passed is withdrawn by the client before it is written, and the runner must refuse an expired one (EXPIRED);
  * `prune` bounds retention: observation files are short-lived, generation files are kept longer so an interrupted inference can still be recovered by retransmission.
The transport never decides anything about a model: it moves files and says when a deadline passed."""
import json
import os
import time
import uuid
from pathlib import Path

from reasoning_contract import OBSERVATION_OPS, RESPONSE_WAIT_S
from reasoning_models import InferenceError, canonical


class SpoolTransport:
    """The client writes <dir>/requests/<request_id>.json atomically and waits for <dir>/responses/<request_id>.json written atomically by the runner. A retransmitted GENERATE has the same
    id and is answered once; an observation never repeats an id. `sleep`, `clock` and `wall_ms` are injectable so tests never wait."""

    def __init__(self, directory, *, poll_s=0.5, clock=time.monotonic, sleep=time.sleep, wall_ms=lambda: int(time.time() * 1000)):
        self.dir = Path(directory)
        self.poll_s, self.clock, self.sleep, self.wall_ms = poll_s, clock, sleep, wall_ms
        self.quarantined = 0
        for d in ("requests", "responses", "quarantine"):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    def _write(self, path, obj):
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(canonical(obj), encoding="utf-8")
        os.replace(tmp, path)

    def _quarantine(self, resp_path, why):
        try:
            os.replace(resp_path, self.dir / "quarantine" / f"{resp_path.stem}.{uuid.uuid4().hex[:8]}.{why}")
            self.quarantined += 1
        except OSError:
            pass

    def _read_response(self, resp_path, rid):
        try:
            doc = json.loads(resp_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            self._quarantine(resp_path, "corrupt")
            return None
        if not isinstance(doc, dict) or doc.get("request_id") != rid:
            self._quarantine(resp_path, "mismatched")
            return None
        return doc

    def __call__(self, req):
        rid = req["request_id"]
        reqp, resp = self.dir / "requests" / f"{rid}.json", self.dir / "responses" / f"{rid}.json"
        exp = (req.get("meta") or {}).get("expires_ms")
        if exp is not None and self.wall_ms() > exp:
            raise InferenceError("TIMEOUT", "the request had already expired before it was sent")
        if not reqp.exists():
            self._write(reqp, req)
        limit = (req.get("limits") or {}).get("timeout_s", 10) + RESPONSE_WAIT_S
        start = self.clock()
        while True:
            if resp.exists():
                doc = self._read_response(resp, rid)
                if doc is not None:
                    return doc
            if self.clock() - start > limit:
                kind = "TIMEOUT" if req["op"] == "generate" else "PROVIDER_UNAVAILABLE"
                raise InferenceError(kind, "no valid response from the runner before the deadline" + (f" ({self.quarantined} response(s) quarantined)" if self.quarantined else ""))
            self.sleep(self.poll_s)


def prune(directory, *, now_s=None, observation_max_age_s=3600, generation_max_age_s=7 * 86400, max_files=5000):
    """Bounded retention. Observation requests and responses expire quickly (they are evidence of a moment, not a record); generation files are kept longer. Quarantined files are kept for
    the generation period. Returns the number removed. Completed inference records live in Fusion's database, not here, and are never touched."""
    now_s = time.time() if now_s is None else now_s
    d = Path(directory)
    removed = 0
    files = []
    for sub in ("requests", "responses", "quarantine"):
        for f in (d / sub).glob("*"):
            if f.is_file():
                files.append(f)
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8")) if f.suffix == ".json" and f.parent.name != "quarantine" else {}
        except (ValueError, OSError):
            doc = {}
        age = now_s - f.stat().st_mtime
        limit = observation_max_age_s if doc.get("op") in OBSERVATION_OPS or (f.parent.name == "responses" and "observation_id" in doc) else generation_max_age_s
        if f.name.endswith(".tmp") and age > observation_max_age_s or age > limit:
            f.unlink(missing_ok=True)
            removed += 1
    rest = sorted((f for f in files if f.exists()), key=lambda f: f.stat().st_mtime)
    for f in rest[: max(0, len(rest) - max_files)]:
        f.unlink(missing_ok=True)
        removed += 1
    return removed
