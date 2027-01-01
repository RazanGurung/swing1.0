# Compatibility report

Method: `cmd/research-compat` (read-only) against a tar copy of Ubuntu `~/jev-lab/research/runtime` (21 MB, no locks or databases), plus read-only
`ssh rajanai` inspection of manifests, release directories and file digests. Nothing on Ubuntu was written.

| Measure | Codex baseline | This release |
|---|---|---|
| Sections checked | 146 | 142 (enumerated per engine from the allowlisted section readers; the difference is counting, not missing sections) |
| Sections available | 145 | 141 |
| Unavailable | 1 | 1 (decision-evaluation `lineage`, optional) |
| Manifest warnings | 63 | **0** |
| Invalid manifests / mixed generations | not reported | 0 / 0 |
| Digest-verified / generation-only / carried-forward | n/a | 49 / 76 / 16 |

Manifest shapes found on Ubuntu: envelope (campaign, economics, promotion, regime, registry, replay, execution, fusion, risk, rehabilitation, weighting) and
legacy top-level (leverage-intelligence, decision-evaluation). Digest convention verified as SHA-256 of the raw file bytes. Snapshot-id equality is enforced
only for legacy manifests, because execution/regime/risk files carry their own per-file snapshot ids.

Leverage "light" publications rewrite five files and leave sixteen carried forward from an earlier full publication; those report their own
generation instead of being flagged. An invalid or unreadable manifest is a distinct state (`invalid`), never treated as absent.

Deployed economics `9769c56-observe2` was reconciled into `research/ubuntu/economics-lab` (timing fix, immutable source reads). Ubuntu-only observe-only
guards were deliberately not copied. One defect also present in the deployed release: `safe_source` crashes on a missing Fusion database; the branch
checks `is_file()` first.

Routes: 179, regenerated from the actual router (`deploy/releases/route-inventory-v2.json`), every research route behind the global token middleware.
