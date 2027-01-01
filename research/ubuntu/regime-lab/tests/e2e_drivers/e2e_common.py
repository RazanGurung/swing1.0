"""Shared by the sibling-engine drivers: emulate MRI's observer timer by placing the snapshot MRI really published most recently at or before `now`."""
import json
import os
import sys
from pathlib import Path


def snapshots(snap_dir):
    return sorted(int(k) for k in json.loads((Path(snap_dir) / "index.json").read_text()))


def publish_latest(snap_dir, regime_dir, now, not_before=None, not_after=None):
    """Copy the newest published labels.json with key <= now (and inside [not_before, not_after]) into the sibling's regime directory. Returns the key or None."""
    keys = [k for k in snapshots(snap_dir) if k <= now and (not_before is None or k >= not_before) and (not_after is None or k <= not_after)]
    if not keys:
        return None
    key = keys[-1]
    regime_dir = Path(regime_dir)
    regime_dir.mkdir(parents=True, exist_ok=True)
    tmp = regime_dir / "labels.json.tmp"
    tmp.write_bytes((Path(snap_dir) / f"{key}.json").read_bytes())
    os.replace(tmp, regime_dir / "labels.json")
    return key


def use_lab(lab_dir):
    sys.path.insert(0, str(lab_dir))
