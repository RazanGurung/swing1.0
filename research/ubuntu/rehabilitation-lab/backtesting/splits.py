"""Chronological, purged and embargoed splits plus the holdout-exposure ledger.

Rules enforced here:
  * never shuffled; segments are contiguous in slot order;
  * the last `purge+embargo` slots of every segment before a boundary are removed so no training label overlaps the next
    segment's information (a label matures four slots after its signal slot);
  * every use of data for diagnosis, selection or holdout testing is written to holdout_exposures; a range already exposed by a
    different cycle is never again described as an untouched holdout."""
from stats import mean


def split(opps, fractions, purge, embargo):
    """opps sorted by slot. Returns {segment: [opps]} for train, development, selection, holdout with purge/embargo applied."""
    ordered = sorted(opps, key=lambda o: o.slot)
    n = len(ordered)
    names = ["train", "development", "selection", "holdout"]
    cuts, acc = [], 0.0
    for name in names[:-1]:
        acc += fractions[name]
        cuts.append(int(round(acc * n)))
    bounds = [0] + cuts + [n]
    out = {}
    gap = purge + embargo
    for k, name in enumerate(names):
        seg = ordered[bounds[k]:bounds[k + 1]]
        if k < len(names) - 1 and bounds[k + 1] < n:
            boundary = ordered[bounds[k + 1]].slot
            seg = [o for o in seg if o.slot + gap <= boundary]
        out[name] = seg
    return out


def fold_bounds(n, folds, min_fold, first_test_fraction=0.4):
    """Equal consecutive test blocks covering the last (1-first_test_fraction) of a series; None if blocks would be too small."""
    start = int(n * first_test_fraction)
    size = (n - start) // folds
    if size < min_fold:
        return None
    return [(start + k * size, start + (k + 1) * size if k < folds - 1 else n) for k in range(folds)]


# ------------------------------------------------------------------------------ ledger
def record_exposure(db, now, model_id, first_slot, last_slot, purpose, ref):
    db.execute("INSERT OR IGNORE INTO holdout_exposures(model_id,first_slot,last_slot,purpose,ref,at_ms) VALUES(?,?,?,?,?,?)",
               (model_id, first_slot, last_slot, purpose, ref, now))


def holdout_available(db, model_id, first_slot, last_slot, cycle_id):
    """A range is an untouched holdout only if no *other* cycle (or any diagnosis/selection use) has exposed an overlapping range."""
    rows = db.execute("SELECT purpose,ref FROM holdout_exposures WHERE model_id=? AND first_slot<=? AND last_slot>=?",
                      (model_id, last_slot, first_slot)).fetchall()
    blockers = [r for r in rows if r["purpose"] in ("diagnosis", "selection", "monitoring") or r["ref"] != cycle_id]
    return (not blockers), [dict(purpose=r["purpose"], ref=r["ref"]) for r in blockers]
