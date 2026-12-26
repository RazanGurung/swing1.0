"""Preliminary diagnostic reports over 24 hours, 7, 30 and 60 days and lifetime.

These are descriptive observations of how each shadow policy compared with Central on the slots that already settled inside each window.
They are NOT the independent review. The frozen weighting-protocol-v1 review (16 consecutive weekly blocks, Bonferroni-adjusted
significance, protected metrics, must beat equal-family weighting) is untouched and is the only thing that can produce a verdict. A diagnostic
can show a promising or unfavourable signal early; it can never be reported as confirmed improvement, and it never changes a weight."""
import json

import configuration as C
from evaluation import review as R
from stats import block_bootstrap, brier, digest, flat_mean, group_blocks, mean

LABEL = "PRELIMINARY_DIAGNOSTIC"
SIGNALS = ("TOO_FEW_OBSERVATIONS", "NO_CLEAR_SIGNAL", "POSITIVE_SIGNAL", "NEGATIVE_SIGNAL")


def latest_settled_slot(db):
    r = db.execute("SELECT max(slot) FROM observations WHERE y IS NOT NULL").fetchone()
    return r[0]


def windows(ext, latest):
    """[(id, slots, first_slot_included)] with the anchor at the newest settled slot (so a quiet period never creates an empty 'last 24h')."""
    out = []
    for wid, slots in ext["diagnostics"]["windows_slots"].items():
        out.append((wid, slots, None if slots is None or latest is None else latest - slots + 1))
    return out


def _stats(rows, key, ext, comparator_name):
    d = ext["diagnostics"]
    n = len(rows)
    if n == 0:
        return dict(n=0, signal="TOO_FEW_OBSERVATIONS", comparator=comparator_name)
    diffs = [brier(r[key], r["y"]) - brier(r["p"], r["y"]) for r in rows]
    gain = mean(diffs)
    out = dict(n=n, gain=gain, brier_policy=mean(brier(r["p"], r["y"]) for r in rows), brier_comparator=mean(brier(r[key], r["y"]) for r in rows), comparator=comparator_name)
    if n < d["min_settled_for_interval"]:
        out.update(ci=None, signal="TOO_FEW_OBSERVATIONS")
    else:
        blocks = [[x for _, x in b] for b in group_blocks(list(zip(rows, diffs)), lambda t: t[0]["slot"], d["block_slots"])]
        ci = block_bootstrap(blocks, flat_mean, d["bootstrap_resamples"], "diag:" + digest([comparator_name, n]))
        out["ci"] = list(ci) if ci else None
        out["signal"] = "NO_CLEAR_SIGNAL" if not ci else "POSITIVE_SIGNAL" if ci[0] > 0 else "NEGATIVE_SIGNAL" if ci[1] < 0 else "NO_CLEAR_SIGNAL"
    called = [r for r in rows if r["action"] in ("long", "short")]
    out["policy_calls"] = len(called)
    out["abstentions"] = n - len(called)
    out["directional_accuracy"] = mean(1.0 if (r["action"] == "long") == bool(r["y"]) else 0.0 for r in called) if called else None
    return out


def _within(rows, first):
    return rows if first is None else [r for r in rows if r["slot"] >= first]


def benchmarks(db, ext, latest, proto):
    """Brier of Central and of every individual member over the same windows, so a policy can be read against its raw ingredients."""
    obs = [dict(slot=r["slot"], y=r["y"], inputs=json.loads(r["inputs"]), central_p=r["central_p"]) for r in db.execute("SELECT slot,y,inputs,central_p FROM observations WHERE y IS NOT NULL ORDER BY slot")]
    out = {}
    for wid, _slots, first in windows(ext, latest):
        sel = _within(obs, first)
        cell = dict(n=len(sel), central=mean(brier(o["central_p"], o["y"]) for o in sel) if sel else None, members={})
        for m in C.MEMBERS:
            cell["members"][m] = mean(brier(o["inputs"][m]["p"], o["y"]) for o in sel) if sel else None
        best = min(((v, m) for m, v in cell["members"].items() if v is not None), default=None)
        cell["best_member"] = dict(member=best[1], brier=best[0]) if best else None
        out[wid] = cell
    return out


def build(db, proto, ext):
    latest = latest_settled_slot(db)
    wins = windows(ext, latest)
    policies = []
    for p in db.execute("SELECT policy_id,kind,role FROM weighting_policies ORDER BY created_ms, policy_id").fetchall():
        rows = R.paired_rows(db, p["policy_id"])
        eq = {(r["asset"], r["slot"]): r for r in R.paired_rows(db, "equal_family@1")} if p["policy_id"] != "equal_family@1" else {}
        eq_rows = [dict(r, cp=eq[(r["asset"], r["slot"])]["p"]) for r in rows if (r["asset"], r["slot"]) in eq]
        cells = {}
        for wid, slots, first in wins:
            sel = _within(rows, first)
            span = None if latest is None else (latest - (first if first is not None else (min((r["slot"] for r in rows), default=latest))) + 1)
            cell = dict(vs_central=_stats(sel, "ip", ext, "central"), covers_full_window=bool(slots is None or (rows and min(r["slot"] for r in rows) <= (first or 0))),
                        slots_in_window=slots, observed_span_slots=span)
            if eq_rows:
                cell["vs_equal_family"] = _stats(_within(eq_rows, first), "cp", ext, "equal_family")
            cells[wid] = cell
        progress = _progress(db, proto, p["policy_id"], rows)
        policies.append(dict(id=p["policy_id"], kind=p["kind"], role=p["role"], windows=cells, protocol_progress=progress,
                             verdict=(db.execute("SELECT verdict FROM policy_status WHERE policy_id=?", (p["policy_id"],)).fetchone() or [None])[0]))
    return dict(label=LABEL, statistically_confirmed=False, anchor_slot=latest,
                windows=[dict(id=w, slots=s) for w, s, _ in wins], policies=policies, benchmarks=benchmarks(db, ext, latest, proto),
                protocol=dict(version=proto["version"], required_blocks=proto["review"]["min_blocks"], block_slots=proto["review"]["block_slots"], alpha=proto["review"]["alpha"],
                              note="Unchanged. These preliminary figures do not shorten, relax or replace the independent review."),
                note="Preliminary diagnostics describe settled shadow decisions inside each window. A positive signal here is a reason to keep observing, not evidence of improvement.")


def _progress(db, proto, policy_id, rows):
    r = proto["review"]
    win = R.window_of(rows, proto)
    done = 0
    if win:
        counts = {}
        for x in rows:
            b = x["slot"] // r["block_slots"]
            if win[0] <= b < win[1]:
                counts[b] = counts.get(b, 0) + 1
        done = sum(1 for c in counts.values() if c >= r["min_labels_per_block"])
    return dict(blocks_complete=done, blocks_required=r["min_blocks"], review_completed=bool(db.execute("SELECT 1 FROM statistical_reviews WHERE policy_id=?", (policy_id,)).fetchone()))
