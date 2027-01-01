#!/bin/sh
# Installs (or updates) the Central Decision Fusion engine on the Ubuntu research server. AUTONOMOUS PAPER TRADING ONLY: no real funds, no control over existing Central.
#
#   sh install-fusion-engine.sh                 # preflight + install files, NO activation (default, non-destructive)
#   sh install-fusion-engine.sh --dry-run       # preflight only, writes nothing
#   sh install-fusion-engine.sh --activate transient    # also start four transient user timers (no daemon-reload)
#   sh install-fusion-engine.sh --activate persistent   # unit files + enable (needs daemon-reload; refused inside the Track A window and without --track-a-verified)
#   --skip-selftest   skip the release self-tests (only when the identical revision was tested elsewhere; they run through the shared guard)
#
# Four jobs, all in jevlabs.slice and all started through ~/jev-capacity/guard (verify these calendars against the deployed schedules before activating):
#   fusion-engine-observer   (guard light,  UTC 00/4:12,20,27:30)  register the immutable decisions for the new 4h slot inside the 30 minute prospective window
#   fusion-engine-positions  (guard light,  UTC every 10 min :05:45) settle and mark the paper positions, publish live snapshots
#   fusion-engine-analysis   (guard heavy,  UTC 02/4:11:30)  attribution, counterfactuals, mistake memory, bounded challenger lifecycle
#   fusion-engine-evaluator  (guard heavy,  UTC 01/2:27:30)  independent comparison with Central and every benchmark
# Light jobs never wait on heavy work; heavy jobs take the shared heavy lock like every other research job.
#
# Idempotent and versioned: every run installs into releases/<version>-<hash>, switches the `current` link atomically and keeps the previous release for
# rollback-fusion-engine.sh. Runtime state (databases, artifacts, reports, logs) is never part of a release and is never touched by install or rollback.
# Nothing here modifies the crontab, existing timers, models, databases or Track A files; no model or external service is downloaded.
set -eu

HOME_DIR=${FUSION_HOME:-$HOME}
ROOT=${FUSION_ROOT:-$HOME_DIR/fusion-lab}
SRC=${FUSION_SRC:-$HOME_DIR/jev-lab/jev/research/ubuntu/fusion-lab}
UNITS=${FUSION_UNITS:-$HOME_DIR/jev-lab/jev/deploy/systemd}
WINDOW_END=${FUSION_WINDOW_END:-2026-12-31T17:24:00Z}   # Track A seven-day verification ends; no daemon-reload before this
DRY=0; ACTIVATE=none; SELFTEST=1
CAP=${FUSION_CAPACITY:-$HOME_DIR/jev-capacity}
TRACKA_OK=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1;;
    --activate) shift; ACTIVATE=${1:-none};;
    --skip-selftest) SELFTEST=0;;
    --track-a-verified) TRACKA_OK=1;;
    -h|--help) sed -n 2,16p "$0"; exit 0;;
    *) echo "unknown option $1" >&2; exit 64;;
  esac; shift
done
case "$ACTIVATE" in none|transient|persistent) ;; *) echo "--activate must be none, transient or persistent" >&2; exit 64;; esac

say(){ printf '%s\n' "$*"; }
fail(){ printf 'PREFLIGHT FAILED: %s\n' "$*" >&2; exit 1; }
now_epoch=$(date -u +%s)
end_epoch=$(date -u -d "$WINDOW_END" +%s)
in_window=0; [ "$now_epoch" -lt "$end_epoch" ] && in_window=1

# ---- 1. read-only preflight ------------------------------------------------------------------------------------------------
[ "$(id -u)" -ne 0 ] || fail "run as the service user, not root"
command -v python3 >/dev/null || fail "python3 not found"
python3 -c 'import sys; assert sys.version_info >= (3, 9)' || fail "python3 >= 3.9 required"
python3 -I -c "import sqlite3; sqlite3.connect(':memory:').execute(\"select json_extract('{\\\"a\\\":1}','\$.a')\")" || fail "sqlite JSON1 support missing"
[ -d "$SRC" ] || fail "source directory $SRC not found (deploy the approved GitHub revision first)"
[ -f "$SRC/engine.py" ] && [ -f "$SRC/protocols/protocol_v1.json" ] || fail "incomplete source tree in $SRC"
free_mb=$(df -Pm "$HOME_DIR" | awk 'NR==2{print $4}')
[ "$free_mb" -ge 2048 ] || fail "only ${free_mb} MB free on $HOME_DIR (2048 MB required)"
cpus=$(nproc); load=$(cut -d' ' -f1 /proc/loadavg)
awk -v l="$load" -v c="$cpus" 'BEGIN{exit !(l < 0.75*c)}' || fail "load average $load too high for $cpus CPUs"
mem_mb=$(awk '/MemAvailable/{printf "%d", $2/1024}' /proc/meminfo)
[ "$mem_mb" -ge 600 ] || fail "only ${mem_mb} MB memory available"
for f in central-lab/state/ledger.db paper-feed/state/feed.db market-archive/state/events.db trackb-ml/state/research.sqlite trackb-structure/state/structure.sqlite; do
  [ -r "$HOME_DIR/$f" ] || say "WARNING: $f not readable; Fusion will register no decision until it exists"
done
# The shared simulation library and Central's pinned mechanics are REQUIRED: Fusion contains no financial simulator of its own and fails closed without them.
EXE="$HOME_DIR/execution-lab/current"
[ -f "$EXE/simulation/settlement.py" ] && [ -f "$EXE/exits/policies.py" ] || fail "the execution engine's simulation library was not found in $EXE (deploy the execution engine first)"
python3 -I - "$HOME_DIR/central-lab" <<'PY' || fail "Central's margin.py/execution.py/bridge.py do not match the reviewed, pinned versions"
import hashlib, sys
from pathlib import Path
pins = {"margin.py": "b9120e4bffe218d287058a4800488bd4d0fb18894f99ffff1e6f7dc009fa6a75", "execution.py": "d8d61130106bfa7085c6c561f728f1e1f2271084fbf00e6ba939c3e62af85c5b", "bridge.py": "b4d4ebfdd4f39279f28e60d6a3b78a348d1ca6e49dcc6362566dd8a1afa46ae6"}
for n, h in pins.items():
    if hashlib.sha256(Path(sys.argv[1], n).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != h:
        sys.exit(1)
PY
say "simulation library and pinned Central mechanics verified"
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if systemctl --user list-units --all --no-legend 'fusion-engine-*' 2>/dev/null | grep -q .; then
  say "NOTE: fusion-engine units already exist; this is an update"
fi
# shared resource protection (jevlabs.slice + guard) is infrastructure owned elsewhere; it must exist before anything is activated
guard_ok=0
if [ -x "$CAP/guard" ] && systemctl --user cat jevlabs.slice >/dev/null 2>&1; then guard_ok=1; say "shared guard and jevlabs.slice present"; else
  say "WARNING: $CAP/guard or jevlabs.slice not found"
  [ "$ACTIVATE" = none ] || fail "refusing to activate without the shared resource guard (heavy jobs must participate in its lock)"
fi
if [ "$ACTIVATE" = persistent ] && [ "$TRACKA_OK" -ne 1 ]; then
  fail "persistent installation needs the operator to confirm that the protected Track A observation and its final verification completed successfully and were not compromised. The date alone is not accepted: re-run with --track-a-verified after checking the verification report."
fi
say "preflight ok: ${free_mb} MB disk, load $load/$cpus cpus, ${mem_mb} MB memory, Track A window inside=$in_window (ends $WINDOW_END)"
[ "$DRY" -eq 1 ] && { say "dry run: nothing written"; exit 0; }
if [ "$ACTIVATE" = persistent ] && [ "$in_window" -eq 1 ]; then
  fail "persistent units need 'systemctl --user daemon-reload', which re-reads every user unit and is not allowed before $WINDOW_END. Use --activate transient now and persistent afterwards."
fi

# ---- 2. integrity baseline (read-only observations of protected things) -------------------------------------------------------
mkdir -p "$ROOT/state" "$ROOT/releases" "$ROOT/artifacts" "$ROOT/reports" "$ROOT/locks" "$ROOT/logs" "$ROOT/configuration"
base="$ROOT/state/integrity-baseline.txt"
if [ ! -f "$base" ]; then
  { printf 'taken=%s\n' "$(date -u +%FT%TZ)"
    printf 'crontab_sha=%s\n' "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
    printf 'user_units_sha=%s\n' "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
    printf 'timers_sha=%s\n' "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^fusion-engine-' | sort | sha256sum | cut -d' ' -f1)"
    printf 'window_sha=%s\n' "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
  } > "$base"
  say "integrity baseline recorded"
fi

# ---- 3. versioned release ---------------------------------------------------------------------------------------------------
tmp=$(mktemp -d "$ROOT/releases/.incoming.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
( cd "$SRC" && tar --exclude='__pycache__' --exclude='*.pyc' --exclude='state' --exclude='artifacts' --exclude='logs' -cf - . ) | ( cd "$tmp" && tar -xf - )
hash=$(cd "$tmp" && find . -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-12)
version=$(python3 -I -c "import sys; sys.path.insert(0,'$tmp'); import configuration as c; print(c.SOFTWARE_VERSION.split('-')[-1])")
rel="$ROOT/releases/$version-$hash"
if [ -d "$rel" ]; then say "release $version-$hash already installed"; else mv "$tmp" "$rel"; trap - EXIT; say "installed release $version-$hash"; fi
if [ "$SELFTEST" -eq 1 ]; then
  # The release self-tests use synthetic candles in temporary databases only. They use the DEPLOYED execution library and Central mechanics (the same files the engine runs on), found through the two variables below.
  if [ "$guard_ok" -eq 1 ]; then
    /usr/bin/systemd-run --user --quiet --collect --wait --pipe --slice=jevlabs.slice -p Nice=19 -p CPUQuota=50% -p MemoryMax=512M \
      "$CAP/guard" heavy /bin/sh -c "export FUSION_EXECUTION_LAB='$EXE' FUSION_CENTRAL_SRC='$HOME_DIR/central-lab'; cd '$rel' && python3 -IBS test.py" >"$ROOT/logs/install-tests.log" 2>&1 || true
    if grep -q '^DEFER' "$ROOT/logs/install-tests.log"; then tail -3 "$ROOT/logs/install-tests.log" >&2; fail "the shared guard deferred the self-tests ($(grep '^DEFER' "$ROOT/logs/install-tests.log" | head -1)); retry later. Link not switched"; fi
  else
    ( cd "$rel" && FUSION_EXECUTION_LAB="$EXE" FUSION_CENTRAL_SRC="$HOME_DIR/central-lab" nice -n 19 python3 -IBS test.py >"$ROOT/logs/install-tests.log" 2>&1 ) || true
  fi
  tail -4 "$ROOT/logs/install-tests.log" | grep -q '^OK' || { tail -20 "$ROOT/logs/install-tests.log" >&2; fail "release self-tests failed; link not switched"; }
  say "release self-tests passed (temporary databases only)"
else say "self-tests skipped by request"; fi
chmod +x "$rel/launch.sh"
prev=$(readlink "$ROOT/current" 2>/dev/null || true)
[ -n "$prev" ] && [ "$prev" != "$rel" ] && ln -sfn "$prev" "$ROOT/previous"
ln -sfn "$rel" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"
python3 -IBS "$ROOT/current/engine.py" --root "$ROOT" --home "$HOME_DIR" --mode status --trigger manual
say "database initialised/migrated at $ROOT/state (no research source was written)"

# ---- 4. optional activation -----------------------------------------------------------------------------------------------------
case "$ACTIVATE" in
  none) say "not activated. Start with: sh $0 --activate transient   (or run one tick by hand: $ROOT/current/launch.sh manual observer)";;
  transient)
    start_transient(){  # name calendar guard-mode launch-mode timeout
      if systemctl --user is-active --quiet "$1.timer"; then say "$1 timer already active"; else
        case "$4" in observer) delay=6;; positions) delay=20;; analysis) delay=35;; evaluator) delay=55;; esac
        /usr/bin/systemd-run --user --on-active="${delay}s" --unit="$1" --slice=jevlabs.slice --on-calendar="$2" \
          --timer-property=AccuracySec=2s --timer-property=RandomizedDelaySec=2s \
          -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=20% -p MemoryMax=256M -p TasksMax=8 -p TimeoutStartSec="$5" -p NoNewPrivileges=yes -p UMask=0077 \
          "$CAP/guard" "$3" /bin/sh "$ROOT/current/launch.sh" timer "$4"
        say "transient $1 timer started ($2, guard $3)"
      fi; }
    start_transient fusion-engine-observer '*-*-* 00/4:40,46,56:30 UTC' light observer 200
    start_transient fusion-engine-positions '*-*-* *:02/10:52 UTC' light positions 200
    start_transient fusion-engine-analysis '*-*-* 02/4:11:30 UTC' heavy analysis 300
    start_transient fusion-engine-evaluator '*-*-* 01/2:12:30 UTC' heavy evaluator 300
    say "transient timers do not survive a reboot; install the persistent units after $WINDOW_END.";;
  persistent)
    mkdir -p "$HOME_DIR/.config/systemd/user"
    for u in fusion-engine-observer.service fusion-engine-observer.timer fusion-engine-positions.service fusion-engine-positions.timer fusion-engine-analysis.service fusion-engine-analysis.timer fusion-engine-evaluator.service fusion-engine-evaluator.timer; do
      sed "s|%h|$HOME_DIR|g" "$UNITS/$u" > "$HOME_DIR/.config/systemd/user/$u"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now fusion-engine-observer.timer fusion-engine-positions.timer fusion-engine-analysis.timer fusion-engine-evaluator.timer
    loginctl enable-linger "$(id -un)" 2>/dev/null || say "NOTE: could not enable linger; the timer runs only while you are logged in"
    say "persistent timer enabled (starts automatically after boot)";;
esac
say "done. Verify with: sh $(dirname "$0")/verify-fusion-engine.sh"
