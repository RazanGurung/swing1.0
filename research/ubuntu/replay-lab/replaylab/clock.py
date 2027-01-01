"""Deterministic virtual market clock.

Historical time advances only by processing events, never by waiting. Events at the same instant are processed in the protocol's fixed order (MARKET_PUBLICATION ...
CORRECTION_EVALUATION), then by (asset, key, sequence), so the outcome never depends on insertion order, dictionary order or hardware. An identical event (same time, kind, asset
and key) is processed once. Every processed event extends a hash chain; a run that is checkpointed, restored and continued ends with exactly the chain of an uninterrupted run.

The clock is a plain object that handlers receive. No code reads the wall clock through it and nothing patches `time` globally."""
import heapq

from .config import EVENT_RANK, EVENT_ORDER, digest, dump


class ClockError(Exception):
    pass


CREATED, RUNNING, PAUSED, STOPPED = "CREATED", "RUNNING", "PAUSED", "STOPPED"


def _event_key(e):
    return (e["t"], EVENT_RANK[e["kind"]], e["asset"] or "", e["key"], e["seq"])


class VirtualClock:
    def __init__(self, start_ms, seed=0):
        self.start_ms = int(start_ms)
        self.now = int(start_ms)
        self.seed = int(seed)
        self.state = CREATED
        self._heap = []
        self._seq = 0
        self._seen = set()                 # (t, kind, asset, key) of every scheduled event: duplicate delivery is a no-op
        self.processed = 0
        self.chain = digest(["replay-chain-v1", self.start_ms, self.seed])
        self.handlers = {}

    # ---- wiring -------------------------------------------------------------------------------------------------------------------
    def on(self, kind, fn):
        if kind not in EVENT_RANK:
            raise ClockError(f"unknown event kind {kind!r}; known: {', '.join(EVENT_ORDER)}")
        self.handlers[kind] = fn
        return self

    def schedule(self, t, kind, asset=None, key="", payload=None):
        """Queue an event. Returns False for a duplicate; raises for an event in the past (that would let a handler rewrite history)."""
        if kind not in EVENT_RANK:
            raise ClockError(f"unknown event kind {kind!r}")
        t = int(t)
        if t < self.now:
            raise ClockError(f"event {kind} at {t} is before the virtual clock ({self.now})")
        ident = (t, kind, asset or "", str(key))
        if ident in self._seen:
            return False
        self._seen.add(ident)
        self._seq += 1
        e = dict(t=t, kind=kind, asset=asset, key=str(key), seq=self._seq, payload=payload or {})
        heapq.heappush(self._heap, (_event_key(e), e))
        return True

    # ---- lifecycle ----------------------------------------------------------------------------------------------------------------
    def start(self):
        if self.state not in (CREATED, PAUSED):
            raise ClockError(f"cannot start from {self.state}")
        self.state = RUNNING

    def pause(self):
        if self.state == RUNNING:
            self.state = PAUSED

    def resume(self):
        if self.state != PAUSED:
            raise ClockError(f"cannot resume from {self.state}")
        self.state = RUNNING

    def stop(self):
        self.state = STOPPED

    def pending(self):
        return len(self._heap)

    def next_time(self):
        return self._heap[0][1]["t"] if self._heap else None

    # ---- execution ----------------------------------------------------------------------------------------------------------------
    def run_next_event(self):
        """Process exactly one event. Returns it, or None when the queue is empty or the clock is not running."""
        if self.state != RUNNING or not self._heap:
            return None
        _, e = heapq.heappop(self._heap)
        self.now = max(self.now, e["t"])
        self.chain = digest([self.chain, e["t"], e["kind"], e["asset"], e["key"], e["payload"]])
        self.processed += 1
        fn = self.handlers.get(e["kind"])
        if fn is not None:
            fn(self, e)
        return e

    def run_until(self, t_ms, max_events=None):
        """Process every event with time <= t_ms (events scheduled by handlers inside the window included). The clock then rests at t_ms."""
        n = 0
        while self.state == RUNNING and self._heap and self._heap[0][1]["t"] <= t_ms:
            if max_events is not None and n >= max_events:
                return n                     # bounded step: resume later, the clock is left at the last processed event
            self.run_next_event()
            n += 1
        if self.state == RUNNING and (max_events is None or n < max_events):
            self.now = max(self.now, int(t_ms))
        return n

    def step_forward(self, delta_ms, max_events=None):
        return self.run_until(self.now + int(delta_ms), max_events)

    def run_accelerated(self, until_ms, budget_events=100_000, should_yield=None):
        """Event-driven acceleration with a hard budget per call (a bounded tick). `should_yield()` lets the caller stop at a safe point (resource pressure)."""
        n = 0
        while self.state == RUNNING and self._heap and self._heap[0][1]["t"] <= until_ms and n < budget_events:
            if should_yield is not None and n and n % 256 == 0 and should_yield():
                break
            self.run_next_event()
            n += 1
        finished = not self._heap or self._heap[0][1]["t"] > until_ms
        if finished and self.state == RUNNING:
            self.now = max(self.now, int(until_ms))
        return dict(events=n, finished=finished, now=self.now, processed=self.processed)

    # ---- checkpoint / restore -----------------------------------------------------------------------------------------------------
    def checkpoint(self):
        pend = sorted((e for _, e in self._heap), key=_event_key)
        state = dict(version=1, start_ms=self.start_ms, now=self.now, seed=self.seed, seq=self._seq, processed=self.processed, chain=self.chain, state=self.state, pending=pend,
                     seen=sorted([list(x) for x in self._seen]))
        state["digest"] = digest({k: v for k, v in state.items() if k != "digest"})
        return state

    @classmethod
    def restore(cls, state, handlers=None):
        body = {k: v for k, v in state.items() if k != "digest"}
        if digest(body) != state.get("digest"):
            raise ClockError("checkpoint digest mismatch: the checkpoint was altered or truncated")
        c = cls(state["start_ms"], state["seed"])
        c.now, c._seq, c.processed, c.chain, c.state = state["now"], state["seq"], state["processed"], state["chain"], state["state"]
        c._seen = {tuple(x) for x in state["seen"]}
        for e in state["pending"]:
            heapq.heappush(c._heap, (_event_key(e), e))
        for k, fn in (handlers or {}).items():
            c.on(k, fn)
        return c

    def describe(self):
        return dict(state=self.state, now=self.now, pending=len(self._heap), processed=self.processed, chain=self.chain, seed=self.seed)


def canonical_events(events):
    """The processing order for a list of events given in any order (used by tests and documentation)."""
    return [e for _, e in sorted(((_event_key(dict(e, seq=i)), e) for i, e in enumerate(events)), key=lambda x: x[0])]


__all__ = ["VirtualClock", "ClockError", "canonical_events", "dump"]
