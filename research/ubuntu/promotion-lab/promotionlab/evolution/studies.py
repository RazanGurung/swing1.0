"""Read-only ingestion of recorded historical studies.

Two kinds are supported and kept strictly apart:
  CAMPAIGN_V1          the running walk-forward campaign (forecasts and directional outcomes only);
  INTELLIGENCE_V2      the matched historical intelligence study (per-arm decisions of the reconstructed Fusion configuration, with the study's own sensitivity P&L bounds).

What this module guarantees
  * nothing is written to a study directory and nothing is copied out of it: a study is registered by digests, counts and the findings derived from it;
  * a file whose recorded checksum does not match, a week that is missing or any row at or after the sealed holdout stops ingestion;
  * the study's own summary is recomputed from its rows and must agree before any finding is derived from it;
  * records of different studies are never pooled into one experiment (`one_study`), and two studies over the same population are never counted as two independent confirmations (`population_digest`);
  * every study is SELECTION_EXPOSED for anything that was chosen by looking at it, so no correction derived from it can be confirmed by it."""
import hashlib
import json
from pathlib import Path

from ..config import dump


class StudyRejected(Exception):
    """The study is incomplete, internally inconsistent or reaches into the protected holdout."""


class StudyPoolingRefused(Exception):
    """Records of different studies were offered to one experiment."""


class StudyChanged(Exception):
    """A study already registered was read again and its content differs."""


def sha(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _read(path):
    return json.loads(Path(path).read_bytes().decode("utf-8"))                       # read-only, no handle kept


def population_digest(keys):
    return sha(sorted([list(k) for k in keys]))


class Study:
    kind = ""
    evidence_class = "HISTORICAL_RECONSTRUCTION"
    selection_exposed = True

    def opportunities(self):
        raise NotImplementedError

    def describe(self):
        raise NotImplementedError


class IntelligenceV2(Study):
    """`~/historical-intelligence-v2/`: week-<first slot>.json files with rows {asset, slot, y, regime, regime_n, used, caps, weights, arms{name:{p,side,lev,reason,fallbacks,low,high}}} and summary.json."""
    kind = "INTELLIGENCE_V2"

    def __init__(self, directory, sealed_from=None, expected_weeks=None):
        self.dir, self.sealed = Path(directory), sealed_from
        self.summary = _read(self.dir / "summary.json")
        files = sorted(self.dir.glob("week-*.json"), key=lambda f: int(f.stem.split("-")[1]))
        want = expected_weeks if expected_weeks is not None else self.summary.get("weeks")
        if want is None or len(files) != want:
            raise StudyRejected(f"expected {want} week files, found {len(files)}")
        self.weeks, self._rows = [], []
        for f in files:
            lo = int(f.stem.split("-")[1])
            w = _read(f)
            if sha(w["rows"]) != w["checksum"]:
                raise StudyRejected(f"{f.name}: the recorded checksum does not match its rows")
            for r in w["rows"]:
                if self.sealed is not None and r["slot"] >= self.sealed:
                    raise StudyRejected(f"{f.name}: slot {r['slot']} is inside the protected holdout (sealed from {self.sealed})")
                self._rows.append(dict(r, week=lo))
            self.weeks.append(lo)
        self._reconcile()

    def _reconcile(self):
        """The study's own summary must be reproducible from its rows. A disagreement means the files are not the study that the summary describes."""
        s, rows = self.summary, self._rows
        if s.get("n") != len(rows):
            raise StudyRejected(f"summary says {s.get('n')} opportunities, rows hold {len(rows)}")
        keys = [(r["asset"], r["slot"]) for r in rows]
        if len(set(keys)) != len(keys):
            raise StudyRejected("an (asset, slot) opportunity appears twice")
        for arm, a in s["arms"].items():
            trades = [r for r in rows if r["arms"][arm]["lev"] > 0]
            brier = sum((r["arms"][arm]["p"] - r["y"]) ** 2 for r in rows) / len(rows)
            pnl = sum(r["arms"][arm].get("high", 0) for r in trades)
            if len(trades) != a["trades"] or abs(brier - a["brier"]) > 1e-9 or abs(pnl - a["high"]) > 1e-6:
                raise StudyRejected(f"arm {arm}: summary (trades {a['trades']}, brier {a['brier']:.10f}, pnl {a['high']:.4f}) disagrees with the rows ({len(trades)}, {brier:.10f}, {pnl:.4f})")

    def opportunities(self):
        return list(self._rows)

    @property
    def study_id(self):
        return "S2-" + sha([self.kind, self.summary.get("source"), self.summary.get("chain")])[:16]

    def describe(self):
        keys = [(r["asset"], r["slot"]) for r in self._rows]
        return dict(study_id=self.study_id, kind=self.kind, source_digest=self.summary.get("source"), chain=self.summary.get("chain"), population_digest=population_digest(keys), n=len(keys),
                    first_slot=min(k[1] for k in keys), last_slot=max(k[1] for k in keys), sealed_from=self.sealed, evidence_class=self.evidence_class, scope=self.summary.get("scope", ""),
                    selection_exposed=1, body=dict(weeks=len(self.weeks), arms=sorted(self.summary["arms"]), execution=self.summary.get("execution"), knowledge=self.summary.get("knowledge"),
                                                    rehabilitation=self.summary.get("rehabilitation"), risk=self.summary.get("risk"), weighting=self.summary.get("weighting"),
                                                    limits="independent overlapping opportunities; P&L is a level-1 sensitivity diagnostic, never a portfolio, compounded return or confirmation"))


class CampaignV1(Study):
    """The V1 campaign's batch files (`<first slot>.json` with `scores`). Forecasts and directional outcomes only: it can support calibration work, never a financial conclusion."""
    kind = "CAMPAIGN_V1"

    def __init__(self, directory, sealed_from=None):
        from .adaptive import CampaignBatches, Guarded
        self.dir = Path(directory)
        self.guard = Guarded(CampaignBatches(directory), sealed_from)
        self.sealed = sealed_from
        from . import evidence as EVD
        cleaned, self.integrity = EVD.clean(self.guard.blocks())               # repeated or contradictory observations never enter the study's population
        self._rows = [dict(r, week=lo) for lo, rows in cleaned for r in rows]
        if not self._rows:
            raise StudyRejected("no batches could be read")
        plan = self.dir / "plan.json"
        self.plan = _read(plan) if plan.exists() else {}

    def opportunities(self):
        return list(self._rows)

    @property
    def study_id(self):
        return "S1-" + sha([self.kind, self.plan.get("source"), sorted({r["week"] for r in self._rows})[:1], self.plan.get("first")])[:16]

    def describe(self):
        keys = [(r["asset"], r["slot"]) for r in self._rows]
        return dict(study_id=self.study_id, kind=self.kind, source_digest=sha([sorted(keys), [round(r["p"], 12) for r in self._rows]]), chain=None, population_digest=population_digest(keys),
                    n=len(keys), first_slot=min(k[1] for k in keys), last_slot=max(k[1] for k in keys), sealed_from=self.sealed, evidence_class=self.evidence_class,
                    scope="walk-forward campaign forecasts and directional outcomes", selection_exposed=1,
                    body=dict(holdout_batches_refused=len(self.guard.refused), limits="no trading outcomes; calibration only"))


def one_study(rows):
    ids = {r.get("study_id") for r in rows}
    if len(ids) > 1:
        raise StudyPoolingRefused(f"records of {len(ids)} different studies cannot be combined: {sorted(map(str, ids))}")


def _population(db, study_id, study):
    """The opportunity keys of a study, so that overlap with another study is exact rather than inferred from a digest. Idempotent; a study that cannot supply keys simply has none."""
    try:
        db.executemany("INSERT OR IGNORE INTO ev_study_population(study_id,asset,slot) VALUES(?,?,?)", [(study_id, r["asset"], r["slot"]) for r in study.opportunities()])
    except (KeyError, TypeError, AttributeError):
        pass


def register(db, now, study):
    """Idempotent. Returns (study_id, newly_registered). A study that was registered with other content is refused."""
    d = study.describe()
    old = db.execute("SELECT source_digest,population_digest,n FROM ev_studies WHERE study_id=?", (d["study_id"],)).fetchone()
    if old:
        if (old["source_digest"], old["population_digest"], old["n"]) != (d["source_digest"], d["population_digest"], d["n"]):
            raise StudyChanged(f"{d['study_id']} was registered with different content")
        _population(db, d["study_id"], study)                                           # a study registered before keys were kept gets them now (identical content, so nothing else changes)
        return d["study_id"], False
    db.execute("INSERT INTO ev_studies VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (d["study_id"], d["kind"], d["source_digest"] or "", d["chain"], d["population_digest"], d["n"], d["first_slot"], d["last_slot"],
                                                                              d["sealed_from"], d["evidence_class"], d["scope"], d["selection_exposed"], now, dump(d["body"])))
    _population(db, d["study_id"], study)
    db.execute("INSERT OR IGNORE INTO ev_exposure(experiment_id,range_start,range_end,role,purpose,at_ms) VALUES(?,?,?,?,?,?)",
               (d["study_id"], d["first_slot"], d["last_slot"] + 1, "SELECTION_EXPOSED", "findings and hypotheses were chosen by looking at this population; it cannot confirm them", now))
    return d["study_id"], True


def independence(db, study_id):
    """Other registered studies over exactly the same opportunities. They share forecasts and outcomes, so agreement between them is one observation, not two."""
    me = db.execute("SELECT population_digest FROM ev_studies WHERE study_id=?", (study_id,)).fetchone()
    return [r[0] for r in db.execute("SELECT study_id FROM ev_studies WHERE population_digest=? AND study_id<>?", (me[0], study_id))] if me else []
