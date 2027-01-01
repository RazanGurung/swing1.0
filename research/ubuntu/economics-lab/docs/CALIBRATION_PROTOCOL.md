# Calibration protocol

Candidates: identity, ridge-shrunk logistic recalibration, isotonic. Chronological folds with an embargo; selection by pooled out-of-sample log loss with a minimum margin (0.0005) and a minimum sample size, otherwise IDENTITY is kept and the status is INSUFFICIENT_EVIDENCE or IDENTITY_NOT_REJECTED. A calibration is fitted only on opportunities that matured before the forecast it scores. Reliability, Brier, log loss and expected calibration error are reported with sample counts.
