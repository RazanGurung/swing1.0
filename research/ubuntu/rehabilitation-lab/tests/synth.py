"""Synthetic fixtures for tests only. Nothing here is ever imported by the engine or appears in production reports."""
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from configuration import B, LAG, Paths, load_protocol, dump  # noqa: E402
from source_adapters.base import Opp, Stream  # noqa: E402


def sig(z):
    return 1 / (1 + math.exp(-z))


def make_opps(n, start=1000, seed=1, signal=0.4, sharpen=1.0, leak=False, shift_after=None):
    """Opportunities with latent probability q = sig(signal*z); parent p = sig(sharpen*signal*z).

    sharpen > 1 makes the parent overconfident; sharpen == 1 is calibrated."""
    g = random.Random(seed)
    out = []
    ys = []
    for k in range(n):
        z = g.gauss(0, 1.5)
        vol = abs(g.gauss(0.01, 0.006))
        q = sig(signal * z)
        y = int(g.random() < q)
        ys.append(y)
        p = sig(sharpen * signal * z)
        p = min(.999, max(.001, p))
        x = (g.gauss(0, vol), g.gauss(0, vol) * 2, g.gauss(0, 0.5), g.gauss(0, 1), vol)
        slot = start + k
        out.append(dict(slot=slot, p=p, y=y, x=x, q=q, z=z))
    freq = sum(ys) / len(ys)
    return out, freq


def visible(rows, freq, now_ms, version=1):
    """Opportunities as the sources would show them at now_ms."""
    out = []
    for r in rows:
        issued = (r["slot"] + 1) * B + LAG + 60_000
        if now_ms < issued:
            continue
        matured = (r["slot"] + 4) * B + LAG
        out.append(Opp(slot=r["slot"], issued_ms=issued, version=version, p=r["p"], base=freq, x=r["x"],
                       y=r["y"] if now_ms >= matured else None, pay=None))
    return out


class FakeSource:
    """In-memory source implementing the adapter interface. `rows`/`freq` define the world; `clock` is the engine clock."""
    name = "ml"

    def __init__(self, clock, rows, freq, model_id="ml-direction-btc:combined", asset="BTC", decision=None, latest=None, fail=False,
                 family="ml_direction"):
        self.clock, self.rows, self.freq = clock, rows, freq
        self.model_id, self.asset, self.decision, self.fail, self.family = model_id, asset, decision, fail, family
        self.latest = latest
        self.reads = 0

    def read(self, check_refit=False):
        from source_adapters.base import SourceError
        self.reads += 1
        if self.fail:
            raise SourceError("synthetic source outage")
        now = self.clock()
        opps = visible(self.rows, self.freq, now)
        st = Stream(model_id=self.model_id, family=self.family, asset=self.asset, source="ml", label="synthetic stream", key="combined",
                    version=1, opps=opps, registry_id="ml-direction-btc", decision=self.decision,
                    latest_source_ms=self.latest if self.latest is not None else now - 60_000)
        return [st], dict(source="ml", problems=[], rows=len(opps), latest_source_ms=st.latest_source_ms, incidents=[])


def test_protocol(tmp, **over):
    """Frozen protocol scaled down for synthetic time; version string differs so it can never be mistaken for production."""
    import json
    body, _ = load_protocol()
    body["version"] = "rehab-protocol-test"
    body["eligibility"].update(min_labeled=100, min_labeled_for_diagnosis=150, stale_source_hours=12, cooldown_days=1)
    body["diagnosis"].update(bootstrap_resamples=60)
    body["historical"].update(min_selection=40, min_holdout=40, min_fold_size=40, bootstrap_resamples=150)
    body["shadow"].update(min_blocks=12, min_labels_per_block=12, min_changed=30, bootstrap_resamples=200)
    for section, vals in over.items():
        body[section].update(vals)
    p = Path(tmp) / "protocol_test.json"
    p.write_text(json.dumps(body))
    return p, body


def test_paths(tmp):
    p = Paths(Path(tmp) / "rehab", Path(tmp) / "home")
    p.ensure()
    return p
