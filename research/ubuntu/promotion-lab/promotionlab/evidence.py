"""Evidence eligibility. One label never hides a weakness in another dimension, and a derived finding never inherits more than its weakest input supports.

Seven dimensions are kept apart (origin, execution completeness, statistical reliability, decision-time availability, data quality, downstream feasibility, independent
validation). `permission` answers one question per use: may this evidence support diagnostic research, challenger generation, or paper promotion? Every gate that already
exists in a source engine stays stricter and is never relaxed here."""
from .config import dump, digest

CLASSES = ("SYNTHETIC", "HISTORICAL_ESTIMATE", "HISTORICAL_RECONSTRUCTION", "HISTORICAL_EXECUTION_SIMULATION", "HISTORICAL_WALK_FORWARD", "HISTORICAL_HOLDOUT", "PROSPECTIVE_SHADOW",
           "PROSPECTIVE_PAPER", "INDEPENDENTLY_VALIDATED")
RANK = {c: i for i, c in enumerate(CLASSES)}
PROSPECTIVE = ("PROSPECTIVE_SHADOW", "PROSPECTIVE_PAPER", "INDEPENDENTLY_VALIDATED")
USES = ("DIAGNOSTIC", "CHALLENGER_GENERATION", "PAPER_PROMOTION")
YES, RESTRICTED, NO = "YES", "RESTRICTED", "NO"

# What each source calls its evidence, mapped onto the shared vocabulary. Anything unrecognised becomes the weakest class that is not synthetic: it is never promoted by a label.
SOURCE_LABELS = {
    "BACKTEST": "HISTORICAL_ESTIMATE", "DECISION_PATH": "HISTORICAL_ESTIMATE", "CANDLE_BOUNDED_ESTIMATE": "HISTORICAL_ESTIMATE", "PROPORTIONAL_ESTIMATE": "HISTORICAL_ESTIMATE",
    "HISTORICAL_RECONSTRUCTION": "HISTORICAL_RECONSTRUCTION", "CONFIRMED_SIMULATION": "HISTORICAL_EXECUTION_SIMULATION", "POSITION_SPECIFIC_SIMULATION": "HISTORICAL_EXECUTION_SIMULATION",
    "WALK_FORWARD": "HISTORICAL_WALK_FORWARD", "HISTORICAL_WALK_FORWARD": "HISTORICAL_WALK_FORWARD", "HISTORICAL_HOLDOUT": "HISTORICAL_HOLDOUT", "PROSPECTIVE_SHADOW": "PROSPECTIVE_SHADOW",
    "PROSPECTIVE_SHADOW_EXECUTION": "PROSPECTIVE_SHADOW", "FUSION_PAPER": "PROSPECTIVE_PAPER", "PROSPECTIVE_PAPER": "PROSPECTIVE_PAPER", "INDEPENDENTLY_VALIDATED": "INDEPENDENTLY_VALIDATED",
    "SYNTHETIC": "SYNTHETIC", "SYNTHETIC_FIXTURE": "SYNTHETIC",
}


def normalise(label, provenance=None):
    """Shared class for a source label. Historical provenance caps a prospective-sounding label: a reconstruction is never prospective."""
    c = SOURCE_LABELS.get(str(label or "").upper(), "HISTORICAL_ESTIMATE")
    if provenance and "HISTORICAL" in str(provenance).upper() and c in PROSPECTIVE:
        return "HISTORICAL_RECONSTRUCTION"
    return c


def weakest(classes):
    classes = [c for c in classes if c]
    return min(classes, key=lambda c: RANK[c]) if classes else "SYNTHETIC"


def claim_allowed(claimed, input_classes):
    """A derived finding may not claim a stronger class than its weakest input."""
    return RANK[claimed] <= RANK[weakest(input_classes)]


def dimensions(evidence_class, flags=(), independent=0, execution="UNKNOWN", availability="UNKNOWN", downstream="UNKNOWN", validated=False, protocol=None):
    blocking = sorted(set(flags) & set(protocol["evidence"]["blocking_flags"])) if protocol else sorted(flags)
    return dict(
        origin="SYNTHETIC" if evidence_class == "SYNTHETIC" else "PROSPECTIVE" if evidence_class in PROSPECTIVE else "HISTORICAL",
        execution_completeness=execution, decision_time_availability=availability, downstream_feasibility=downstream,
        data_quality="FLAGGED" if blocking else "CLEAN", blocking_flags=blocking, independent_validation="EVALUATOR_VALIDATED" if validated else "NONE",
        statistical_reliability=("ADEQUATE_FOR_CONCLUSION" if independent >= 100 else "ADEQUATE_FOR_SCREENING" if independent >= (protocol["evidence"]["min_independent_for_correction_screening"] if protocol else 5) else "INSUFFICIENT"),
        independent_count=int(independent))


def permission(evidence_class, dims, fixture=False):
    """{use: YES|RESTRICTED|NO} plus the reasons that keep it from being YES."""
    out, why = {}, {u: [] for u in USES}
    clean = dims["data_quality"] == "CLEAN" and dims["execution_completeness"] == "COMPLETE" and dims["downstream_feasibility"] == "VERIFIED"
    out["DIAGNOSTIC"] = YES
    # challenger generation
    if evidence_class == "SYNTHETIC":
        out["CHALLENGER_GENERATION"] = YES if fixture else NO
        why["CHALLENGER_GENERATION"].append("synthetic evidence is for test fixtures only")
    elif evidence_class in ("HISTORICAL_ESTIMATE", "HISTORICAL_RECONSTRUCTION"):
        out["CHALLENGER_GENERATION"] = RESTRICTED
        why["CHALLENGER_GENERATION"].append("an estimate or reconstruction may only prompt a data-quality or targeted investigation")
    elif not clean:
        out["CHALLENGER_GENERATION"] = RESTRICTED
        for k in ("execution_completeness", "downstream_feasibility"):
            if dims[k] != ("COMPLETE" if k == "execution_completeness" else "VERIFIED"):
                why["CHALLENGER_GENERATION"].append(f"{k} is {dims[k]}")
        if dims["blocking_flags"]:
            why["CHALLENGER_GENERATION"].append("blocking flags: " + ", ".join(dims["blocking_flags"]))
    else:
        out["CHALLENGER_GENERATION"] = YES
    if dims["statistical_reliability"] == "INSUFFICIENT" and out["CHALLENGER_GENERATION"] == YES:
        out["CHALLENGER_GENERATION"] = RESTRICTED
        why["CHALLENGER_GENERATION"].append(f"only {dims['independent_count']} independent opportunities")
    # paper promotion
    prospective = evidence_class in PROSPECTIVE
    if not prospective:
        out["PAPER_PROMOTION"] = NO
        why["PAPER_PROMOTION"].append("historical evidence can never support a paper promotion; only prospective, independently validated evidence can")
    elif dims["independent_validation"] != "EVALUATOR_VALIDATED":
        out["PAPER_PROMOTION"] = NO
        why["PAPER_PROMOTION"].append("no independent validation yet")
    elif not clean or dims["statistical_reliability"] != "ADEQUATE_FOR_CONCLUSION":
        out["PAPER_PROMOTION"] = NO
        why["PAPER_PROMOTION"].append("evidence is incomplete or the independent sample is too small")
    else:
        out["PAPER_PROMOTION"] = YES
    return out, {u: w for u, w in why.items() if w}


# ---- independent opportunity accounting -------------------------------------------------------------------------------------------------------------------
def opportunity_id(asset, decision_cutoff):
    return digest(["opportunity", str(asset), int(decision_cutoff) if decision_cutoff is not None else None])[:24]


def cluster_id(decision_cutoff, bar_ms=14_400_000):
    """BTC and ETH decided in the same 4h bar are strongly correlated; for screening they form one cluster. The independent evaluator applies its own, stricter treatment for promotion."""
    return None if decision_cutoff is None else int(decision_cutoff) // bar_ms


def effective_independent(opportunities):
    """Counted opportunities -> (distinct opportunities, distinct 4h clusters). Scenarios, leverages, margins and repeated replays never add to either number."""
    ids = {o["opportunity_id"] for o in opportunities}
    clusters = {cluster_id(o.get("decision_cutoff")) for o in opportunities if o.get("decision_cutoff") is not None}
    return len(ids), len(clusters)
