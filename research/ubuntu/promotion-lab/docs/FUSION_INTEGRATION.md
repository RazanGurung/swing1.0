# Fusion integration

Changes in `fusion-lab` are additive and a no-op when no request exists: migration 3 (`fusion_promotion_requests`, append-only), `receiver.py`, three hooks in `analysis.run()` / the promotion check / the observe loop, and `promotion_requests_dir` in `configuration.py`. Fusion's 143 tests pass (137 before).

The receiver accepts only strict key sets, an id matching `^[AR]-[A-Za-z0-9_.-]{4,64}$`, max_leverage 20, real_trading false, validity at most 24 h, a sha256 evidence digest, a candidate/policy/digest that match Fusion's records and an unchanged incumbent champion. Anything else is recorded as rejected with the reason.

Fusion's native PATTERN-origin promotions keep working as before; the controller records their receipts but cannot block them.
