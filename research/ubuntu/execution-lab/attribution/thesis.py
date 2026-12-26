"""Trade thesis monitoring: does a LATER, already-published forecast still support the original directional thesis?
Uses only forecasts whose availability time is <= now. Never invents continuous predictions between genuine model updates."""

INVALID_BAND = 0.02


def status(side, original_p, updates, now_ms, horizon_ms):
    if now_ms >= horizon_ms:
        return "FORECAST_EXPIRED"
    ups = sorted((u for u in updates if u["available_ms"] <= now_ms), key=lambda u: u["available_ms"])
    if not ups:
        return "INSUFFICIENT_INFORMATION"
    orig = side * (original_p - 0.5)
    signs = [(1 if side * (u["p"] - 0.5) > 0 else -1) for u in ups]
    if len(set(signs)) > 1 and len(ups) > 1:
        return "CONFLICTING_EVIDENCE"
    cur = side * (ups[-1]["p"] - 0.5)
    if cur <= -INVALID_BAND:
        return "THESIS_INVALIDATED"
    if orig > 0 and cur < orig * 0.5:
        return "THESIS_WEAKENING"
    if orig > 0 and cur > orig * 1.25:
        return "THESIS_STRENGTHENING"
    return "THESIS_INTACT"
