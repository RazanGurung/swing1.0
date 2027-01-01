# Deployment (for Codex; nothing here has been run on Ubuntu)

Order: (1) deploy the Fusion-lab change (migration 3 + receiver) — it is a no-op until a request exists; (2) deploy the Go read-only API and web build (new `PEZ_RESEARCH_PROMOTION_DIR`; when unset the directory is `promotion` next to the research directory); (3) stage the controller.

```
sh deploy/install-promotion-engine.sh                   # dry run
sh deploy/install-promotion-engine.sh --staged           # copy release, print activation command
ln -sfn <release> ~/promotion-lab/current
sh deploy/verify-promotion-engine.sh                     # read-only checks
sh deploy/install-promotion-engine.sh --transient-shadow # ONE OBSERVE_ONLY tick under systemd-run
```
Persistent timer: `--persistent-shadow --track-a-verified` is refused by the script by design; Codex installs `promotion-engine-tick.{service,timer}` after review. `--automatic-paper` is refused outright; enabling an automatic mode is a separate human decision via `python3 -I run.py --root ... set-mode` after the Track A window, a deployment verification and Fusion's receiver being present.

Rollback: `deploy/rollback-promotion-engine.sh --apply` removes only the controller's own units and release link. Reversing a policy change is done by the controller's rollback path (or Fusion's lifecycle), never by deleting files.
