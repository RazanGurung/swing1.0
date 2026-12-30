"""The existing implementations this package reuses, loaded by path so that the deployed copies (~/economics-lab/current, ~/fusion-lab/current) or the repository copies serve equally.
Nothing here re-implements them: calibration, bootstrap statistics, Fusion's decision-path analysis and the shared expected-value function stay where they are."""
import importlib
import sys
from contextlib import contextmanager
from pathlib import Path

UBUNTU = Path(__file__).resolve().parents[3]                       # research/ubuntu in the repository; the deployed layout passes explicit directories instead


class Unavailable(Exception):
    """A reused implementation could not be loaded. Callers report this explicitly; they never fall back to a simplified substitute."""


@contextmanager
def _on_path(directory):
    d = str(directory)
    sys.path.insert(0, d)
    try:
        yield
    finally:
        try:
            sys.path.remove(d)
        except ValueError:
            pass


class Kit:
    """economics calibration + fusion statistics + fusion decision path, from two code directories."""

    def __init__(self, fusion_dir=None, economics_dir=None, replay_dir=None):
        self.replay_dir = Path(replay_dir) if replay_dir else UBUNTU / "replay-lab"
        self.fusion_dir = Path(fusion_dir) if fusion_dir else UBUNTU / "fusion-lab"
        self.economics_dir = Path(economics_dir) if economics_dir else UBUNTU / "economics-lab"
        self._cache = {}

    def _load(self, key, directory, module):
        if key in self._cache:
            return self._cache[key]
        if not Path(directory).is_dir():
            raise Unavailable(f"{directory} is not available")
        try:
            with _on_path(directory):
                mod = importlib.import_module(module)
        except Exception as e:                                          # noqa: BLE001 - any import problem is one explicit condition
            raise Unavailable(f"{module}: {type(e).__name__}: {e}")
        self._cache[key] = mod
        return mod

    def replay(self, name):
        """A module of the existing replay engine (replay-lab), loaded by path: runner, stateful, variants, sources, config, db, fusionkit."""
        return self._load("replay." + name, self.replay_dir, "replaylab." + name)

    @property
    def calibration(self):
        return self._load("calibration", self.economics_dir, "economicslab.calibration")

    @property
    def stats(self):
        return self._load("stats", self.fusion_dir, "stats")

    @property
    def correction(self):
        return self._load("correction", self.fusion_dir, "correction")

    @property
    def economics_core(self):
        return self._load("economics_core", self.fusion_dir, "economics_core")

    @property
    def bounded(self):
        """replay-lab's candle-bounded position settlement: the existing position-specific simulator for any side, leverage and margin."""
        return self._load("bounded", self.replay_dir, "replaylab.bounded")

    @property
    def sources(self):
        return self._load("sources", self.replay_dir, "replaylab.sources")

    def replay_protocol(self):
        import json
        return json.loads((self.replay_dir / "protocols" / "replay_protocol_v1.json").read_text(encoding="utf-8"))

    def has_economics(self):
        """True when the loaded Fusion understands economics@1 parameters (the deployed release of 2026-12-29 does not)."""
        try:
            return hasattr(self.correction, "tunable_bounds") and bool(self.economics_core.BOUNDS)
        except Unavailable:
            return False

    def fusion_protocol(self):
        import json
        f = self.fusion_dir / "protocols" / "protocol_v1.json"
        if not f.is_file():
            raise Unavailable(f"{f} is not available")
        return json.loads(f.read_text(encoding="utf-8"))

    def tunable_bounds(self):
        """The parameters the loaded Fusion's own review accepts, with their bounds."""
        c = self.correction
        proto = self.fusion_protocol()
        if hasattr(c, "tunable_bounds"):
            return c.tunable_bounds(proto)
        return {k: list(v) for k, v in proto["learning"]["bounds"].items()}
