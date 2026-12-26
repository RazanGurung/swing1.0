#!/bin/sh
# Installs (or updates) the Autonomous Entry and Exit Intelligence Engine (with the position-specific simulator) on the Ubuntu research server.
#
#   sh install-execution-engine.sh                 # preflight + install files, NO activation (default, non-destructive)
#   sh install-execution-engine.sh --dry-run       # preflight only, writes nothing
#   sh install-execution-engine.sh --activate transient    # also start two transient user timers (no daemon-reload)
#   sh install-execution-engine.sh --activate persistent   # unit files + enable (needs daemon-reload; refused inside the Track A window)
#   --skip-selftest   skip the release self-tests (only when the identical revision was tested elsewhere; they are heavy and run through the shared guard)
#
# Two jobs, both in jevlabs.slice and both started through ~/jev-capacity/guard:
#   execution-engine-observer  (guard light, every 5 minutes)  registers shadow entry/exit decisions; never waits on heavy work
#   execution-engine-analysis  (guard heavy, hourly at :21)    position-specific simulation, reconciliation, attribution; shares the one heavy flock
#
# Idempotent and versioned: every run installs into releases/<version>-<hash>, switches the `current` link atomically and keeps the
# previous release for rollback-execution-engine.sh. Runtime state (databases, artifacts, reports, logs) is never part of a release and is
# never touched by install or rollback. Nothing here modifies the crontab, existing timers, models, databases or Track A files.
set -eu

HOME_DIR=${EXECUTION_HOME:-$HOME}
ROOT=${EXECUTION_ROOT:-$HOME_DIR/execution-lab}
SRC=${EXECUTION_SRC:-$HOME_DIR/jev-lab/jev/research/ubuntu/execution-lab}
UNITS=${EXECUTION_UNITS:-$HOME_DIR/jev-lab/jev/deploy/systemd}
WINDOW_END=${EXECUTION_WINDOW_END:-2026-12-31T17:24:00Z}   # Track A seven-day verification ends; no daemon-reload before this
DRY=0; ACTIVATE=none; SELFTEST=1
CAP=${EXECUTION_CAPACITY:-$HOME_DIR/jev-capacity}
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1;;
    --activate) shift; ACTIVATE=${1:-none};;
    --skip-selftest) SELFTEST=0;;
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
for f in central-lab/state/ledger.db central-lab/margin.py central-lab/execution.py central-lab/bridge.py; do
  [ -r "$HOME_DIR/$f" ] || say "WARNING: $f not readable; the matching source will report 'unavailable' until it exists"
done
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if systemctl --user list-units --all --no-legend 'execution-engine-observer*' 'execution-engine-analysis*' 2>/dev/null | grep -q .; then
  say "NOTE: execution-engine units already exist; this is an update"
fi
# shared resource protection (jevlabs.slice + guard) is infrastructure owned elsewhere; it must exist before anything is activated
guard_ok=0
if [ -x "$CAP/guard" ] && systemctl --user cat jevlabs.slice >/dev/null 2>&1; then guard_ok=1; say "shared guard and jevlabs.slice present"; else
  say "WARNING: $CAP/guard or jevlabs.slice not found"
  [ "$ACTIVATE" = none ] || fail "refusing to activate without the shared resource guard (heavy jobs must participate in its lock)"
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
    printf 'timers_sha=%s\n' "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^execution-engine-' | sort | sha256sum | cut -d' ' -f1)"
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
  # The release self-tests exercise Central's own (hash-pinned) mechanics. A release holds no sibling Central code, so expose a private
  # READ-ONLY COPY of exactly the three pinned modules to the tests. The originals are only read; the tests re-verify every hash and fail
  # closed on a mismatch, and they use temporary databases only.
  tdeps="$ROOT/artifacts/selftest-central"
  rm -rf "$tdeps"; mkdir -p "$tdeps"
  for f in margin.py execution.py bridge.py; do
    [ -r "$HOME_DIR/central-lab/$f" ] || fail "cannot read $HOME_DIR/central-lab/$f; the self-tests need Central's pinned modules (use --skip-selftest only if this exact revision was tested elsewhere)"
    cp "$HOME_DIR/central-lab/$f" "$tdeps/$f"
  done
  chmod a-w "$tdeps"/*.py
  # The self-tests are heavy (several minutes of CPU). Run them inside the shared budget and behind the shared heavy lock when the guard exists.
  if [ "$guard_ok" -eq 1 ]; then
    /usr/bin/systemd-run --user --quiet --collect --wait --pipe --slice=jevlabs.slice -p Nice=19 -p CPUQuota=50% -p MemoryMax=512M \
      "$CAP/guard" heavy /bin/sh -c "cd '$rel' && EXECUTION_TEST_CENTRAL='$tdeps' python3 -IBS test.py" >"$ROOT/logs/install-tests.log" 2>&1 || true
    if grep -q '^DEFER' "$ROOT/logs/install-tests.log"; then tail -3 "$ROOT/logs/install-tests.log" >&2; fail "the shared guard deferred the self-tests ($(grep '^DEFER' "$ROOT/logs/install-tests.log" | head -1)); retry later. Link not switched"; fi
  else
    ( cd "$rel" && EXECUTION_TEST_CENTRAL="$tdeps" nice -n 19 python3 -IBS test.py >"$ROOT/logs/install-tests.log" 2>&1 ) || true
  fi
  tail -4 "$ROOT/logs/install-tests.log" | grep -q '^OK' || { tail -20 "$ROOT/logs/install-tests.log" >&2; fail "release self-tests failed; link not switched"; }
  rm -rf "$tdeps"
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
  none) say "not activated. Start with: sh $0 --activate transient   (or run one tick by hand: $ROOT/current/launch.sh manual)";;
  transient)
    start_transient(){  # name calendar guard-mode launch-mode timeout
      if systemctl --user is-active --quiet "$1.timer"; then say "$1 timer already active"; else
        /usr/bin/systemd-run --user --unit="$1" --slice=jevlabs.slice --on-calendar="$2" \
          --timer-property=AccuracySec=30s --timer-property=RandomizedDelaySec=15s \
          -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=20% -p MemoryMax=256M -p TasksMax=8 -p TimeoutStartSec="$5" -p NoNewPrivileges=yes -p UMask=0077 \
          "$CAP/guard" "$3" /bin/sh "$ROOT/current/launch.sh" timer "$4"
        say "transient $1 timer started ($2, guard $3)"
      fi; }
    start_transient execution-engine-observer '*:2/5' light light 200
    start_transient execution-engine-analysis '*:21' heavy heavy 300
    say "transient timers do not survive a reboot; install the persistent units after $WINDOW_END.";;
  persistent)
    mkdir -p "$HOME_DIR/.config/systemd/user"
    for u in execution-engine-observer.service execution-engine-observer.timer execution-engine-analysis.service execution-engine-analysis.timer; do
      sed "s|%h|$HOME_DIR|g" "$UNITS/$u" > "$HOME_DIR/.config/systemd/user/$u"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now execution-engine-observer.timer execution-engine-analysis.timer
    loginctl enable-linger "$(id -un)" 2>/dev/null || say "NOTE: could not enable linger; the timer runs only while you are logged in"
    say "persistent timer enabled (starts automatically after boot)";;
esac
say "done. Verify with: sh $(dirname "$0")/verify-execution-engine.sh"
