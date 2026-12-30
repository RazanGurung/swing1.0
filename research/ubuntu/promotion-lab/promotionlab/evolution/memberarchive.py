"""Read-only adapter from the records the system already keeps to the model-accountability measurements.

Where the six member probabilities live (verified against the code that writes them, not assumed):
  * Fusion's `fusion_decision_inputs`: one row per decision and member (`price`, `activity`, `combined`, `structure`, `levels`, `volume_reference`) with `p_original`, the raw probability Fusion
    consumed (the `FORECAST_FUSION` stage records the same six values in `data.original`), together with eligibility, rehabilitation level and weight;
  * Fusion's `fusion_decisions`: asset, slot, action (`TRADE` / `NO_TRADE`) per portfolio, so selected and rejected opportunities can be separated;
  * the outcome the members are scored on is the trackb-ml label (the 4h bar two slots later closes above its open), taken from the EXISTING candle archive through `outcome_from_bars`.
Selection metadata (which candidate each engine recorded as its choice) is NOT in Fusion's tables. It is read from a campaign batch file only when the file carries it in a recognised shape; otherwise
the answer is UNAVAILABLE with the reason, never a guess.

Nothing is written, copied or edited. A row at or after the protected holdout is refused and counted; the same observation seen twice counts once (evidence integrity), and an observation with fewer
than the six members is excluded and counted."""
import json
from pathlib import Path

from .. import db as DB
from . import evidence as EVD

MEMBERS = ("price", "activity", "combined", "structure", "levels", "volume_reference")
B = 14_400_000
WEEK = 42


def outcome_from_bars(bars):
    """y_of(asset, slot) = 1 when bar slot+3 closes above the open of bar slot+2 (the trackb-ml label); None while either bar is missing. `bars` is {(asset, slot): dict(o, c)}."""
    def y_of(asset, slot):
        a, b = bars.get((asset, slot + 2)), bars.get((asset, slot + 3))
        return None if a is None or b is None else int(b["c"] > a["o"])
    return y_of


def records(fusion_db, y_of, portfolio="fusion-primary", sealed_from=None, first_slot=None, last_slot=None):
    """(records, report). record = dict(slot, asset, y, members, traded, week), the shape `accountability` consumes."""
    db = DB.open_db(fusion_db, readonly=True)
    try:
        rows = db.execute("SELECT d.decision_id,d.asset,d.slot,d.action,i.member,i.p_original FROM fusion_decisions d JOIN fusion_decision_inputs i ON i.decision_id=d.decision_id "
                          "WHERE d.portfolio_id=? ORDER BY d.slot,d.asset,d.decision_id,i.member", (portfolio,)).fetchall()
    finally:
        db.close()
    grouped = {}
    for r in rows:
        grouped.setdefault((r["decision_id"], r["asset"], r["slot"], r["action"]), {})[r["member"]] = float(r["p_original"])
    rep = dict(decisions=len(grouped), refused_holdout=0, incomplete_members=0, outcome_unavailable=0, out_of_range=0)
    cand = []
    for (did, asset, slot, action), mem in grouped.items():
        if sealed_from is not None and slot >= sealed_from:
            rep["refused_holdout"] += 1
            continue
        if (first_slot is not None and slot < first_slot) or (last_slot is not None and slot > last_slot):
            rep["out_of_range"] += 1
            continue
        if set(mem) != set(MEMBERS):
            rep["incomplete_members"] += 1
            continue
        y = y_of(asset, slot)
        if y is None:
            rep["outcome_unavailable"] += 1
            continue
        cand.append(dict(slot=slot, asset=asset, y=y, members=mem, traded=action == "TRADE", week=slot // WEEK))
    cleaned, events = EVD.clean([(0, cand)])
    rep.update(duplicates_dropped=EVD.counts(events)[EVD.IDENTICAL], conflicts_quarantined=EVD.counts(events)[EVD.CONFLICT], records=len(cleaned[0][1]))
    return cleaned[0][1], rep


# ---- recorded selection metadata ------------------------------------------------------------------------------------------------------------------------------------------------
def selection_batches(directory, consumed="RAW"):
    """Per-family selection records from campaign batch files that carry them as `selection` = {family: {choice, baseline}} (or a list of such dicts with `family`). `consumed` is what the consumer
    reads: Fusion reads the raw per-model probabilities (`fusion_decision_inputs.p_original`), so the default is RAW. Returns (batches, status)."""
    out, seen_any = [], False
    for f in sorted(Path(directory).glob("[0-9]*.json"), key=lambda x: int(x.stem) if x.stem.isdigit() else 0):
        if not f.stem.isdigit():
            continue
        doc = json.loads(f.read_text(encoding="utf-8"))
        sel = doc.get("selection")
        if not sel:
            continue
        seen_any = True
        items = [dict(family=k, **v) for k, v in sel.items()] if isinstance(sel, dict) else list(sel)
        for it in items:
            if "family" in it and "choice" in it and ("baseline" in it or "baseline_name" in it):
                out.append(dict(family=it["family"], choice=it["choice"], baseline_name=it.get("baseline_name", it.get("baseline")), consumed=consumed, week=int(f.stem)))
    if not out:
        return [], dict(status="UNAVAILABLE", reason=("batch files carry no recognised selection metadata (expected `selection` as {family: {choice, baseline}})" if not seen_any
                                                       else "selection metadata is present but not in a recognised shape"))
    return out, dict(status="AVAILABLE", batches=len(out))
