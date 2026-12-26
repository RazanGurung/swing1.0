"""Trade Decision Attribution integration, contract `attribution-v1` (optional, read-only).

The attribution engine publishes ~/jev-lab/research/runtime/attribution/model_findings.json:
  data = {findings: [{member, asset, code, severity: info|warning|critical, n, window_start_ms, window_end_ms, detail}]}
Findings are attached to a member's explanation and shown on the reliability page as context (for example "recurring overconfidence in
extreme volatility"). They never change a weight by themselves: a weight changes only through settled-outcome evidence that this
engine measures. The contract is deliberately small so the independent attribution branch can publish it without importing this code."""
import configuration as C
from adapters import contracts

NAME = "model_findings.json"
SEVERITIES = ("info", "warning", "critical")


def load(paths, now_ms, max_age_ms=24 * 3600 * 1000):
    data, health = contracts.read_snapshot(paths.attribution_dir, NAME, now_ms, max_age_ms)
    if data is None:
        return dict(health=health, findings=[])
    out = []
    try:
        for f in data["findings"]:
            if f["member"] in C.MEMBERS and f["asset"] in C.ASSETS and f["severity"] in SEVERITIES and isinstance(f["code"], str) and type(f["n"]) is int:
                out.append(dict(member=f["member"], asset=f["asset"], code=f["code"][:60], severity=f["severity"], n=f["n"], detail=str(f.get("detail", ""))[:200]))
        if len(out) > 2000:
            raise ValueError("too many findings")
    except (KeyError, TypeError, ValueError) as err:
        return dict(health=dict(health, status="invalid", detail=f"rejected: {err}"), findings=[])
    return dict(health=dict(health, findings=len(out)), findings=out)


def context_for(info, asset, member):
    mine = [f for f in info["findings"] if f["asset"] == asset and f["member"] == member]
    return dict(source="attribution", findings=mine[:5], used_for="context only; no weight is changed") if mine else None
