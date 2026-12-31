"""Fusion's published research questions -> the existing historical experiment contract. A thin consumer, not an engine.

Fusion's Central Brain publishes append-only questions (`brain_questions`): a hypothesis, the incumbent's parameters, one bounded change, the assets involved, and where the evidence came from. This
module reads them read-only from Fusion's database and asks each one through `experiment.run`, the same contract every other research question uses, so every guarantee of that contract applies
unchanged: the sealed holdout is unreachable, 20x is the ceiling, the evidence level is never raised silently, an identical question runs once, registration happens before execution, and a
result can never authorise anything.

What a question may NOT supply: the historical range (it is always the discovery window of the recorded archive, which the live evidence that raised the question never covered, so a pass here is
an independent look rather than a replay of the same data), the evidence level, the protocol or the origin class beyond the contract's closed list."""
import json
import sqlite3

from ..db import open_db
from . import contract as K
from . import experiment as X

VERSION = "brain-questions-v1"
DEFAULT_FEATURES = ("HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES")


def read_questions(fusion_db_path):
    """Read-only. Returns (questions, note). A Fusion that predates the table, or an unreadable file, is reported, never guessed at."""
    try:
        db = open_db(fusion_db_path, readonly=True)
    except sqlite3.Error as e:
        return [], f"UNAVAILABLE: {e}"
    try:
        out = []
        for r in db.execute("SELECT * FROM brain_questions ORDER BY at_ms, question_id"):
            q = dict(r)
            for k in ("assets", "required_features"):
                q[k] = json.loads(q[k])
            for k in ("incumbent", "challenger", "evidence"):
                q[k] = json.loads(q[k])
            out.append(q)
        return out, "OK"
    except sqlite3.Error as e:
        return [], f"NOT_PUBLISHED: {e}"
    finally:
        db.close()


def to_request(q, boundaries=X.BOUNDARIES):
    """Returns (request, None) or (None, reason). Nothing about the range or evidence level comes from the question."""
    if q.get("origin") not in K.ORIGINS:
        return None, f"origin {q.get('origin')!r} is not one of the contract's classes"
    feats = [f for f in q.get("required_features") or DEFAULT_FEATURES]
    changes = (q.get("challenger") or {}).get("changes") or {}
    if not changes or not q.get("assets"):
        return None, "the question names no bounded change or no asset"
    first, last = boundaries["discovery_start"], boundaries["discovery_stop_exclusive"] - 1
    return X.make_request(question=q["question_id"], incumbent=q["incumbent"], challenger=q["challenger"], assets=q["assets"], first_slot=first, last_slot=last, features=feats,
                          params={k: v[1] for k, v in changes.items()}, origin=q["origin"]), None


def run_pending(db, now, fusion_db_path, executor, *, limit=2, available=X.DEFAULT_AVAILABLE):
    """Ask up to `limit` questions that have not been asked yet. Returns a report; refusals are reported with their reasons and nothing is retried here."""
    qs, note = read_questions(fusion_db_path)
    out = dict(version=VERSION, source=note, published=len(qs), asked=[], duplicates=0, refused=[], skipped=[])
    for q in qs:
        if len(out["asked"]) >= limit:
            break
        req, why = to_request(q)
        if req is None:
            out["skipped"].append(dict(question_id=q["question_id"], reason=why))
            continue
        try:
            resp = X.run(db, now, req, executor, available=available)
        except X.ExperimentRefused as e:
            out["refused"].append(dict(question_id=q["question_id"], reasons=e.reasons))
            continue
        if resp.get("executed") is False and resp.get("duplicate_of"):
            out["duplicates"] += 1
            continue
        out["asked"].append(dict(question_id=q["question_id"], experiment_id=req["experiment_id"], status=resp["experiment_status"], next_action=resp["next_eligible_action"],
                                 promotion_eligible=resp["promotion_eligible"], authorises_production=resp["authorises_production"]))
    return out
