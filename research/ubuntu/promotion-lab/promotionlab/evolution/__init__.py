"""Closed-loop evolution: completes the learning loop that the promotion controller already starts.

It reads failures the controller recorded (pm_failures), investigates why each one failed with Fusion's OWN decision pipeline, generates a justified alternative or a justified
termination, and remembers what it tried. It also evaluates competing forecast-correction methods on historical blocks with strictly past-only selection.

It never edits a policy, never raises the 20x ceiling, never touches Track A, the running campaign or its protected holdout, and its only influence on Fusion is a validated
proposal file that Fusion's own receiver reviews exactly like any other research proposal."""
VERSION = "evolution-0.1.0"
