# Fusion integration

Changes in `fusion-lab` are additive and a no-op when no request exists: migration 3 (`fusion_promotion_requests`, append-only), `receiver.py`, three hooks in `analysis.run()` / the promotion check / the observe loop, and `promotion_requests_dir` in `configuration.py`. Fusion's 143 tests pass (137 before).

The receiver accepts only strict key sets, an id matching `^[AR]-[A-Za-z0-9_.-]{4,64}$`, max_leverage 20, real_trading false, validity at most 24 h, a sha256 evidence digest, a candidate/policy/digest that match Fusion's records and an unchanged incumbent champion. Anything else is recorded as rejected with the reason.

Fusion's native PATTERN-origin promotions keep working as before; the controller records their receipts but cannot block them.

## Deployed pre-decision integration (preserved)

Codex deployed a Fusion pre-decision risk and execution integration on Ubuntu (release `0.1.0-c2291e0dfbb5-replay15d5fd0-b1-diag2-asof1-pre1`) that was not in git. This branch now carries it, copied byte-for-byte from the deployed release: `fusion_predecision.py`, `pre/` (including `sources.txt` hashes), `pipeline.py`, and the engine/launcher hunks (per-portfolio risk and execution snapshots, the execution-lab read-only Landlock rule). The receiver adds only two lines to `engine.py` (import and the entries-paused skip). Against the deployed release the remaining differences are this branch's additive correction/receiver work (`analysis.py`, `configuration.py`, `database.py`, `publish.py`, `correction.py`, `receiver.py`) and the decision-evaluation inbox directory in `launch.sh`.

Any future release must start from the deployed `fusion_predecision.py`/`pre/`/`pipeline.py`; do not replace them with older copies. The 143 Fusion tests and 50 promotion tests pass with the integration present. Not verified: the deployed pre-decision path running together with the receiver on Ubuntu data.
