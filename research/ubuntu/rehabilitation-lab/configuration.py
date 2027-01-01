"""Static configuration, classifications, lifecycle definition and frozen-protocol loading.

Nothing here is read from the network or from research databases. Thresholds that decide scientific
outcomes live in protocols/protocol_v1.json and are hash-pinned when first stored in the engine database.
"""
import hashlib
import json
from pathlib import Path

SOFTWARE_VERSION = "rehab-engine-1.0.0"
SCHEMA_TARGET = 1

B = 14_400_000          # one 4h candle in milliseconds
DAY = 6 * B
WEEK = 7 * DAY
LAG = 1_800_000         # existing 30 minute prospective eligibility threshold

HERE = Path(__file__).resolve().parent
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"

# --- Classifications of monitored models -----------------------------------
HEALTHY = "HEALTHY"
INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
DECLINING = "DECLINING"
UNDERPERFORMING = "UNDERPERFORMING"
REJECTED = "REJECTED"
REHABILITATION_ELIGIBLE = "REHABILITATION_ELIGIBLE"
REHABILITATION_IN_PROGRESS = "REHABILITATION_IN_PROGRESS"
WAITING_FOR_DATA = "WAITING_FOR_DATA"
BLOCKED = "BLOCKED"
UNSUPPORTED = "UNSUPPORTED"
CLASSIFICATIONS = (HEALTHY, INSUFFICIENT_EVIDENCE, DECLINING, UNDERPERFORMING, REJECTED,
                   REHABILITATION_ELIGIBLE, REHABILITATION_IN_PROGRESS, WAITING_FOR_DATA, BLOCKED, UNSUPPORTED)

# --- Candidate verdicts ------------------------------------------------------
V_INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
V_HIST_FAILED = "HISTORICAL_SCREEN_FAILED"
V_WF_FAILED = "WALK_FORWARD_FAILED"
V_SHADOW = "SHADOW_TESTING"
V_NO_IMPROVEMENT = "NO_MEASURABLE_IMPROVEMENT"
V_IMPROVED = "IMPROVED"
V_DEGRADED = "DEGRADED"
V_INCONCLUSIVE = "INCONCLUSIVE"
V_INTEGRITY = "INTEGRITY_FAILURE"
V_SUCCESS = "REHABILITATION_SUCCESSFUL"
V_REJECTED = "REHABILITATION_REJECTED"
VERDICTS = (V_INSUFFICIENT, V_HIST_FAILED, V_WF_FAILED, V_SHADOW, V_NO_IMPROVEMENT, V_IMPROVED, V_DEGRADED,
            V_INCONCLUSIVE, V_INTEGRITY, V_SUCCESS, V_REJECTED)
TERMINAL_VERDICTS = (V_HIST_FAILED, V_WF_FAILED, V_NO_IMPROVEMENT, V_DEGRADED, V_INTEGRITY, V_SUCCESS, V_REJECTED)

# --- Cycle lifecycle ----------------------------------------------------------
STAGES = ("MONITORING", "UNDERPERFORMANCE_DETECTED", "ELIGIBILITY_CHECK", "FAILURE_DIAGNOSIS",
          "IMPROVEMENT_HYPOTHESIS", "CANDIDATE_GENERATION", "HISTORICAL_BACKTEST", "WALK_FORWARD",
          "SHADOW_TEST", "INDEPENDENT_COMPARISON", "PROMOTION_OR_REJECTION", "KNOWLEDGE_RETENTION", "CLOSED")
NEXT_STAGE = {a: b for a, b in zip(STAGES, STAGES[1:])}
STATUS = ("PENDING", "RUNNING", "COMPLETED", "FAILED", "DEFERRED", "WAITING")

PROVENANCE = ("AUTONOMOUS", "MANUAL", "MANUALLY_ASSISTED", "UNKNOWN")

# --- Approved interventions. The engine can only ever apply names listed here. -------------
POST_HOC = ("probability_shrinkage", "platt_calibration", "volatility_conditioned_calibration",
            "confidence_abstention", "regime_abstention")
REFIT = ("ridge_regularization", "feature_removal", "training_window", "recency_weighting", "class_weighting")
APPROVED_STRATEGIES = POST_HOC + REFIT

# --- ML model definition mirrored from trackb-ml (verified against design.json at runtime) -----------
ML_FAMILY_COLUMNS = {"price": [0, 1, 2], "activity": [3, 4], "combined": [0, 1, 2, 3, 4]}
ML_FEATURES = ("one bar return", "six bar return", "body divided by range", "log relative volume", "six bar RMS")
ML_TRAIN, ML_FOLD = 1680, 168
ML_KEYS = tuple(k + t for k in ML_FAMILY_COLUMNS for t in ("", "_adjusted"))
ASSETS = ("BTC", "ETH")
BASE = "frequency"

# Absolute floor for every resource decision; the systemd unit enforces the hard limits.
RESOURCES = {
    "max_loadavg_per_cpu": 0.75,
    "min_free_disk_mb": 1024,
    "min_free_mem_mb": 400,
    "max_runtime_s": 240,
    "max_db_mb": 2048,
}


def dump(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes()
    body = json.loads(raw)
    return body, sha(raw)


class Paths:
    """Runtime layout. Source stays in git, mutable state lives under root (never committed)."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "rehabilitation.db"
        self.artifacts = self.root / "artifacts"
        self.reports = self.root / "reports"
        self.locks = self.root / "locks"
        self.logs = self.root / "logs"
        self.config = self.root / "configuration"
        self.publish = self.home / "jev-lab/research/runtime/rehabilitation"
        self.regime_dir = self.home / "jev-lab/research/runtime/regime"   # optional Market Regime Intelligence labels (read-only)
        # protected sources (read-only)
        self.ml_models_db = self.home / "ml-evaluation/state/models.db"
        self.ml_report = self.home / "ml-evaluation/state/report.json"
        self.ml_research_db = self.home / "trackb-ml/state/research.sqlite"
        self.ml_design = self.home / "trackb-ml/ml/design.json"
        self.ml_seed = self.home / "trackb-ml/data/candles_4h.csv"
        self.analytical_db = self.home / "analytical-evaluation/state/audit.db"
        self.analytical_report = self.home / "analytical-evaluation/state/report.json"
        self.evaluation_db = self.home / "evaluation-lab/state/evaluation.db"
        self.promotion_db = self.home / "promotion-lab/state/promotion.db"   # read-only: specialist feedback from failed corrections
        self.feedback_flag = self.config / "specialist_feedback.enabled"     # operator switch: while this file is absent, feedback is neither read nor used (behaviour is unchanged)

    def ensure(self):
        for p in (self.state, self.artifacts, self.reports, self.locks, self.logs, self.config):
            p.mkdir(parents=True, exist_ok=True)
