"""Drive the REAL rehabilitation diagnostics with MRI's real labels: available, absent, stale.
argv: lab_dir snap_dir out_json first_slot n_slots"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_common as X  # noqa: E402

lab, snap, out, first, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
X.use_lab(lab)
sys.path.insert(0, str(Path(lab) / "tests"))
import synth  # noqa: E402
import configuration as C  # noqa: E402
from configuration import B  # noqa: E402
from diagnostics import diagnose, mri, regimes  # noqa: E402
from reporting import export  # noqa: E402
from source_adapters.base import Stream  # noqa: E402

PROTO = C.load_protocol()[0]
key = X.snapshots(snap)[-1]
doc = json.loads((Path(snap) / f"{key}.json").read_text())["data"]
labels = doc["assets"]["BTC"]["labels"]


def label_for(at_ms):
    best = None
    for l in labels:
        if l["start_ms"] <= at_ms and l["available_ms"] <= at_ms and (best is None or l["start_ms"] > best["start_ms"]):
            best = l
    return best


# A parent that is calibrated except while MRI says the market is bearish, where it is strongly overconfident.
good, f1 = synth.make_opps(n, start=first, seed=101, sharpen=1.0)
bad, f2 = synth.make_opps(n, start=first, seed=102, sharpen=4.0)
rows = []
for k in range(n):
    slot = first + k
    issued = (slot + 1) * B + C.LAG + 60_000
    lab = label_for(issued)
    src = bad if (lab and lab["regime"].startswith("bearish")) else good
    r = dict(src[k])
    r["slot"] = slot
    rows.append(r)
freq = (f1 + f2) / 2
now = (rows[-1]["slot"] + 10) * B
res = dict(key=key, first=first, n=n)


def stream():
    opps = synth.visible(rows, freq, now)
    return Stream(model_id="m1", family="ml_direction", asset="BTC", source="ml", label="t", key="combined", version=1, opps=opps, latest_source_ms=1), opps


def phase(name, directory, at):
    mri.refresh(directory, at)
    s, opps = stream()
    found = diagnose.diagnose(s, PROTO, 1)
    tagged = regimes.tag(opps, asset="BTC")
    res[name] = dict(
        health=dict(mri.HEALTH), exported=export._mri_health(),
        tags=[[o.issued_ms, o.regime.get("mri_regime"), o.regime.get("mri_transition"), o.regime.get("trend")] for o in tagged],
        mri_findings=[dict(affected=x["affected_regime"], n=x["sample_size"], code=x["code"], interventions=x["interventions"]) for x in found if x["measured"].get("dimension") == "mri_regime"],
        other_findings=sorted(x["code"] for x in found if x["measured"].get("dimension") != "mri_regime"),
    )


tmp = tempfile.mkdtemp()
X.publish_latest(snap, tmp, 10 ** 18)
phase("available", tmp, now)
gen_ms = key
phase("stale", tmp, gen_ms + 13 * 3_600_000)
phase("missing", str(Path(tmp) / "nothing-here"), now)
shutil.rmtree(tmp, ignore_errors=True)
Path(out).write_text(json.dumps(res), encoding="utf-8")
