# research/

Home of the independently managed Python research workspace (quantitative
metrics, benchmarks, memory/retrieval, agents). Only source code belongs here.

What is tracked today:

| Path | Purpose |
|------|---------|
| `publisher/jev_publish.py` | Stdlib-only helpers that write the published-file contract read by the JEV Research Lab (atomic snapshots + append-only events). |
| `tests/test_publish.py` | Tests for the helpers: `python -I -m unittest discover -s research/tests` |
| `dev-fixtures/make_fixtures.py` | **Development fixtures only.** Writes clearly labelled sample data for previewing the UI. Never point production at its output. |

Never commit: SQLite databases, benchmark/result dumps, collected datasets,
model files, virtual environments, credentials or logs (see `.gitignore`).

The contract and deployment notes live in [../docs/RESEARCH_LAB.md](../docs/RESEARCH_LAB.md).
