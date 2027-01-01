"""The shared evidence identity contract.

Six different things are called "an observation" across JEV. They are not interchangeable, and treating a unique row id as proof of independence is the mistake this contract exists to stop.

  opportunity   the underlying market event: instrument, venue, canonical decision slot, forecast horizon, target definition, data resolution and execution assumption.
                Everything measured about one opportunity shares one price path, so two measurements of it are never two independent market observations.
  observation   one measured or simulated outcome of an opportunity from one source ("this scenario settled at +4.1").
  experiment    one policy / portfolio / challenger / model / scenario evaluated on an opportunity. Several experiments on one opportunity are legitimate and comparable (matched), not duplicates.
  revision      a change in what a stored piece of evidence SAYS. Attempt times, revision numbers, ordering and serialisation are operational and never make a revision.
  lineage       where an observation came from and what happened to it on the way (source, parent, evidence class, model and policy versions, assumptions, availability time, digest).
  independence  a property a POPULATION is declared to have (see `Population`); it is never inferred from identity alone.

The functions are pure and deterministic and use only the standard library. Each engine keeps its own primary keys; this module defines how they map onto the six identities so that counts can be
compared across engines. A component that cannot supply a field says so (None) and the identity is then built from what exists, never from invented values."""
import hashlib
import json
import math

OPERATIONAL_KEYS = frozenset({"rev", "revision", "evaluated_ms", "evaluation_ms", "attempt", "attempts", "last_attempt_ms", "updated_ms", "scheduled_ms", "recorded_ms", "run_id", "at_ms", "created_ms", "idem"})
SEPARATE_EVIDENCE_CLASSES = ("PROSPECTIVE", "HISTORICAL_RECONSTRUCTION", "SYNTHETIC", "RECONSTRUCTED")


def _norm(v):
    if isinstance(v, float):
        return round(v, 10)
    if isinstance(v, dict):
        return {str(k): _norm(x) for k, x in sorted(v.items(), key=lambda kv: str(kv[0]))}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v


def canonical(obj):
    return json.dumps(_norm(obj), sort_keys=True, separators=(",", ":"), default=str)


def digest(obj, n=20):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()[:n]


def opportunity_id(instrument, slot, *, venue=None, horizon=None, target=None, resolution=None, execution=None):
    """The market event. Fields a component cannot supply are None and are part of the identity as such, so two components agree only when they genuinely describe the same event."""
    return "OPP-" + digest(["opportunity", instrument, venue, slot, horizon, target, resolution, execution])


def observation_id(opportunity, source, kind="OUTCOME"):
    """One measured or simulated outcome of an opportunity from one source. The same source reporting the same kind twice is one observation."""
    return "OBS-" + digest(["observation", opportunity, source, kind])


def experiment_id(opportunity, subject):
    """A policy, portfolio, challenger, model or scenario evaluated on an opportunity."""
    return "EXP-" + digest(["experiment", opportunity, subject])


def semantic(obj, ignore=OPERATIONAL_KEYS):
    """The content of a record with every operational field removed, recursively. Two records with equal semantic content say the same thing."""
    if isinstance(obj, dict):
        return {k: semantic(v, ignore) for k, v in obj.items() if k not in ignore}
    if isinstance(obj, (list, tuple)):
        return [semantic(x, ignore) for x in obj]
    return obj


def semantic_digest(obj, ignore=OPERATIONAL_KEYS):
    return digest(semantic(obj, ignore), 24)


def revision_id(observation, content):
    """A revision of an observation exists only when its semantic content differs from every earlier one."""
    return "REV-" + digest([observation, semantic_digest(content)])


def lineage(source, *, opportunity=None, evidence_class=None, parent=None, versions=None, assumptions=None, provenance=None, available_ms=None, evaluated_ms=None, content=None):
    """The origin and transformation history of one observation. `digest` covers the semantic parts only, so re-recording the same evidence later does not change it."""
    body = dict(source=source, opportunity=opportunity, evidence_class=evidence_class, parent=parent, versions=versions or {}, assumptions=assumptions or {}, provenance=provenance, available_ms=available_ms)
    return dict(body, evaluated_ms=evaluated_ms, digest=digest([body, semantic(content) if content is not None else None], 24))


def keeps_classes_separate(*classes):
    """Historical, synthetic, reconstructed and prospective evidence must never be pooled into one claim."""
    return len({c for c in classes if c}) <= 1


# ---- populations ----------------------------------------------------------------------------------------------------------------------------------------------------------
class Population:
    """What a set of records is worth. Counts are kept apart on purpose: raw rows, unique observations, unique opportunities. Independent evidence is a DECLARED property: the number of
    opportunities, optionally reduced to clusters when a dependence structure is supplied. It is never larger than the unique opportunities, and never grows because a record was repeated,
    re-exported, re-evaluated, or seen through a second study of the same market events."""

    def __init__(self):
        self.raw = 0
        self.observations = set()
        self.opportunities = {}                       # opportunity -> set of observations
        self.classes = set()

    def add(self, opportunity, observation=None, evidence_class=None):
        self.raw += 1
        if observation is not None:
            self.observations.add(observation)
        self.opportunities.setdefault(opportunity, set())
        if observation is not None:
            self.opportunities[opportunity].add(observation)
        if evidence_class:
            self.classes.add(evidence_class)
        return self

    def summary(self, clusters=None):
        n_opp = len(self.opportunities)
        out = dict(raw_records=self.raw, unique_observations=len(self.observations) if self.observations else None, unique_opportunities=n_opp,
                   independent_evidence=n_opp, redundant_records=self.raw - (len(self.observations) if self.observations else n_opp),
                   evidence_classes=sorted(self.classes), classes_separate=keeps_classes_separate(*self.classes) or len(self.classes) <= 1)
        out["effective_sample_size"] = None if clusters is None else effective_sample_size({o: clusters[o] for o in self.opportunities if o in clusters})
        return out


def effective_sample_size(cluster_of):
    """Opportunities grouped into dependence clusters (overlapping holding periods, one time block, one shared study). The number of independent CLUSTERS is the conservative figure; Kish's
    n_eff over cluster sizes is reported next to it. With no clustering supplied the answer is None: an unknown is never reported as the unadjusted count."""
    if not cluster_of:
        return None
    sizes = {}
    for c in cluster_of.values():
        sizes[c] = sizes.get(c, 0) + 1
    tot = sum(sizes.values())
    return dict(clusters=len(sizes), opportunities=tot, kish=round(tot * tot / sum(v * v for v in sizes.values()), 3) if tot else 0.0,
                basis="opportunities within a cluster are treated as one dependent group; the number of independent groups is the conservative figure")


def overlap_clusters(windows, min_gap=0):
    """Greedy grouping of holding periods [(opportunity, start, end)] into clusters of mutually overlapping exposure: two trades at different timestamps can still share the same market move."""
    out, cur_end, cid = {}, None, -1
    for o, s, e in sorted(windows, key=lambda w: (w[1], w[2], str(w[0]))):
        if cur_end is None or s > cur_end + min_gap:
            cid += 1
            cur_end = e
        else:
            cur_end = max(cur_end, e)
        out[o] = cid
    return out


def pair_matches(a, b):
    """Matched treatments: {opportunity: value} for two experiments over the same opportunities. Only opportunities present in BOTH are comparable; each is one paired difference."""
    keys = sorted(set(a) & set(b), key=str)
    return [(k, a[k], b[k], a[k] - b[k]) for k in keys if all(isinstance(x, (int, float)) and not math.isnan(x) for x in (a[k], b[k]))]
