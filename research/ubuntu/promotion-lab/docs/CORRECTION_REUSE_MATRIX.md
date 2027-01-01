# Reuse matrix

| Existing component | Capability | Limitation found | Modification | Interface reused |
|---|---|---|---|---|
| followup.py | grouping, dispositions, retry budget | no production sync; shortfall unstructured | sync first; `shortfall`; knowledge hook | `ST.resolve`, `_handle_group` |
| store.py | digests, memory, lineage | none | none | `parameter_digest`, `material_key` |
| behavior.py | effect, dependent_failure | no blocker/stage detail | extra fields | `BH.effect` |
| diagnose.py / taxonomy.py | diagnosis, vocabulary | single cause | structured shortfall, 12 entries | `DG.diagnose_group` |
| contract.py / experiment.py / executor.py | request, holdout refusal, real pipeline replay | no portfolio simulator | escalation builder only | `XP.make_request` |
| autonomy.py | next-candidate cycle | off by default | untouched | - |
| db.py | read-only snapshot | fixed 32 MiB | per-source limits, named errors | `open_db` |
No new engine, lab, scheduler, simulator, archive, promotion system or experiment registry was created.
