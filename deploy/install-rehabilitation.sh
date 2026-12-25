#!/bin/sh
# Installs (or updates) the Autonomous Model Rehabilitation Engine on the Ubuntu research server.
#
#   sh install-rehabilitation.sh                 # preflight + install files, NO activation (default, non-destructive)
#   sh install-rehabilitation.sh --dry-run       # preflight only, writes nothing
#   sh install-rehabilitation.sh --activate transient    # also start a transient user timer (no daemon-reload)
#   sh install-rehabilitation.sh --activate persistent   # unit files + enable (needs daemon-reload; refused inside the Track A window)
#
# Idempotent and versioned: every run installs into releases/<version>-<hash>, switches the `current` link atomically and keeps the
# previous release for rollback-rehabilitation.sh. Runtime state (databases, artifacts, reports, logs) is never part of a release and is
# never touched by install or rollback. Nothing here modifies the crontab, existing timers, models, databases or Track A files.
set -eu

HOME_DIR=${REHAB_HOME:-$HOME}
ROOT=${REHAB_ROOT:-$HOME_DIR/rehabilitation-lab}
SRC=${REHAB_SRC:-$HOME_DIR/jev-lab/jev/research/ubuntu/rehabilitation-lab}
UNITS=${REHAB_UNITS:-$HOME_DIR/jev-lab/jev/deploy/systemd}
WINDOW_END=${REHAB_WINDOW_END:-2026-12-31T17:24:00Z}   # Track A seven-day verification ends; no daemon-reload before this
DRY=0; ACTIVATE=none
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1;;
    --activate) shift; ACTIVATE=${1:-none};;
    -h|--help) sed -n 2,12p "$0"; exit 0;;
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
for f in ml-evaluation/state/models.db trackb-ml/state/research.sqlite trackb-ml/ml/design.json analytical-evaluation/state/audit.db; do
  [ -r "$HOME_DIR/$f" ] || say "WARNING: $f not readable; the matching source will report 'unavailable' until it exists"
done
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if systemctl --user list-units --all --no-legend 'rehabilitation-engine*' 2>/dev/null | grep -q .; then
  say "NOTE: rehabilitation-engine units already exist; this is an update"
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
    printf 'timers_sha=%s\n' "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^rehabilitation-engine' | sort | sha256sum | cut -d' ' -f1)"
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
( cd "$rel" && python3 -IBS test.py >"$ROOT/logs/install-tests.log" 2>&1 ) || { tail -20 "$ROOT/logs/install-tests.log" >&2; fail "release self-tests failed; link not switched"; }
say "release self-tests passed (temporary databases only)"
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
    if systemctl --user is-active --quiet rehabilitation-engine.timer; then say "timer already active"; else
      /usr/bin/systemd-run --user --unit=rehabilitation-engine --on-calendar='*:3/5' \
        --timer-property=AccuracySec=30s --timer-property=RandomizedDelaySec=15s \
        -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=20% -p MemoryMax=256M -p TasksMax=8 -p RuntimeMaxSec=300 -p NoNewPrivileges=yes -p UMask=0077 \
        /bin/sh "$ROOT/current/launch.sh" timer
      say "transient timer started (every 5 minutes at :03,:08,...). It does not survive a reboot; install the persistent units after $WINDOW_END."
    fi;;
  persistent)
    mkdir -p "$HOME_DIR/.config/systemd/user"
    for u in rehabilitation-engine.service rehabilitation-engine.timer; do
      sed "s|%h|$HOME_DIR|g" "$UNITS/$u" > "$HOME_DIR/.config/systemd/user/$u"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now rehabilitation-engine.timer
    loginctl enable-linger "$(id -un)" 2>/dev/null || say "NOTE: could not enable linger; the timer runs only while you are logged in"
    say "persistent timer enabled (starts automatically after boot)";;
esac
say "done. Verify with: sh $(dirname "$0")/verify-rehabilitation.sh"
