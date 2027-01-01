"""How trustworthy a simulated outcome is. Precision of the accounting and prospective provenance are different questions:
a reconstructed position can have exact accounting and still be retrospective evidence."""
ACTUAL_CENTRAL_EXECUTION = "ACTUAL_CENTRAL_EXECUTION"
PROSPECTIVE_SHADOW_EXECUTION = "PROSPECTIVE_SHADOW_EXECUTION"
HISTORICAL_POSITION_REPLAY = "HISTORICAL_POSITION_REPLAY"
POSITION_SPECIFIC_SIMULATION = "POSITION_SPECIFIC_SIMULATION"
SCALED_MARGIN_ESTIMATE = "SCALED_MARGIN_ESTIMATE"
CONSERVATIVE_BOUNDED_ESTIMATE = "CONSERVATIVE_BOUNDED_ESTIMATE"
INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"
UNRESOLVED = "UNRESOLVED"

CLASSES = (ACTUAL_CENTRAL_EXECUTION, PROSPECTIVE_SHADOW_EXECUTION, HISTORICAL_POSITION_REPLAY, POSITION_SPECIFIC_SIMULATION,
           SCALED_MARGIN_ESTIMATE, CONSERVATIVE_BOUNDED_ESTIMATE, INCOMPLETE_EVIDENCE, UNRESOLVED)
# Only these may support a confirmed-improvement claim. Scaled estimates, bounds, incomplete and unresolved outcomes never do.
CONFIRMABLE = frozenset({ACTUAL_CENTRAL_EXECUTION, PROSPECTIVE_SHADOW_EXECUTION, HISTORICAL_POSITION_REPLAY, POSITION_SPECIFIC_SIMULATION})

RECONCILIATION = ("EXACT_REPLAY", "WITHIN_ROUNDING_TOLERANCE", "APPROXIMATE_EXECUTION", "INCOMPLETE_MARKET_PATH", "MISSING_FUNDING",
                  "LIQUIDATION_AMBIGUITY", "SOURCE_MISMATCH", "ACCOUNTING_MISMATCH", "UNRESOLVED")


def confirmable(evidence_class):
    return evidence_class in CONFIRMABLE


def scaled_margin_estimate(original_pnl_usd, proposed_margin_usd, reference_margin_usd=500.0):
    """The old proportional approximation, kept ONLY as an explicitly labelled diagnostic. It is never a position-specific result."""
    return dict(net_pnl_usd=original_pnl_usd * proposed_margin_usd / reference_margin_usd, evidence=SCALED_MARGIN_ESTIMATE, approximate=True,
                note="proportional scaling of Central's recorded PnL; ignores execution price, slippage, capacity, funding and liquidation at the new size")
