#!/bin/sh
# Installs (or updates) the Autonomous Market Regime Intelligence Engine on the Ubuntu research server.
#
#   sh install-regime-engine.sh                 # preflight + install files, NO activation (default, non-destructive)
#   sh install-regime-engine.sh --dry-run       # preflight only, writes nothing
#   sh install-regime-engine.sh --activate transient    # also start two transient user timers (no daemon-reload)
#   sh install-regime-engine.sh --activate persistent   # unit files + enable (needs daemon-reload; refused inside the Track A window and without --track-a-verified)
#   --skip-selftest   skip the release self-tests (only when the identical revision was tested elsewhere; they are heavy and run through the shared guard)
#
# Two jobs, both in jevlabs.slice and both started through ~/jev-capacity/guard. Regime labels only change when a 4h candle closes, so neither job
# polls: every five-minute offset (:0-:4 mod 5) is already used by another observer.
#   regime-engine-observer  (guard light, 3 runs after each 4h close, UTC :06:30 :16:30 :26:30)  classify the new candle inside the 30 minute prospective window
#   regime-engine-analysis  (guard heavy, every 4h at UTC :47:30)  reconstruction, mistakes, challenger research, evaluation, downstream attribution
#
# Idempotent and versioned: every run installs into releases/<version>-<hash>, switches the `current` link atomically and keeps the
# previous release for rollback-regime-engine.sh. Runtime state (databases, artifacts, reports, logs) is never part of a release and is
# never touched by install or rollback. Nothing here modifies the crontab, existing timers, models, databases or Track A files.
set -eu

HOME_DIR=${REGIME_HOME:-$HOME}
ROOT=${REGIME_ROOT:-$HOME_DIR/regime-lab}
SRC=${REGIME_SRC:-$HOME_DIR/jev-lab/jev/research/ubuntu/regime-lab}
UNITS=${REGIME_UNITS:-$HOME_DIR/jev-lab/jev/deploy/systemd}
WINDOW_END=${REGIME_WINDOW_END:-2026-12-31T17:24:00Z}   # Track A seven-day verification ends; no daemon-reload before this
DRY=0; ACTIVATE=none; SELFTEST=1
CAP=${REGIME_CAPACITY:-$HOME_DIR/jev-capacity}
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
for f in jev-lab/research/storage/jev_market.db central-lab/state/ledger.db weighting-lab/state/weighting.db; do
  [ -r "$HOME_DIR/$f" ] || say "WARNING: $f not readable; the matching evidence will report 'unavailable' until it exists"
done
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if systemctl --user list-units --all --no-legend 'regime-engine-observer*' 'regime-engine-analysis*' 2>/dev/null | grep -q .; then
  say "NOTE: regime-engine units already exist; this is an update"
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
    printf 'timers_sha=%s\n' "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^regime-engine-' | sort | sha256sum | cut -d' ' -f1)"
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
  # The release self-tests use synthetic candles in temporary databases only; tests that need sibling labs skip themselves when those labs are absent.
  if [ "$guard_ok" -eq 1 ]; then
    /usr/bin/systemd-run --user --quiet --collect --wait --pipe --slice=jevlabs.slice -p Nice=19 -p CPUQuota=50% -p MemoryMax=512M \
      "$CAP/guard" heavy /bin/sh -c "cd '$rel' && python3 -IBS test.py" >"$ROOT/logs/install-tests.log" 2>&1 || true
    if grep -q '^DEFER' "$ROOT/logs/install-tests.log"; then tail -3 "$ROOT/logs/install-tests.log" >&2; fail "the shared guard deferred the self-tests ($(grep '^DEFER' "$ROOT/logs/install-tests.log" | head -1)); retry later. Link not switched"; fi
  else
    ( cd "$rel" && nice -n 19 python3 -IBS test.py >"$ROOT/logs/install-tests.log" 2>&1 ) || true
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
    start_transient regime-engine-observer '*-*-* 00/4:06,16,26:30 UTC' light light 200
    start_transient regime-engine-analysis '*-*-* 00/4:47:30 UTC' heavy heavy 300
    say "transient timers do not survive a reboot; install the persistent units after $WINDOW_END.";;
  persistent)
    mkdir -p "$HOME_DIR/.config/systemd/user"
    for u in regime-engine-observer.service regime-engine-observer.timer regime-engine-analysis.service regime-engine-analysis.timer; do
      sed "s|%h|$HOME_DIR|g" "$UNITS/$u" > "$HOME_DIR/.config/systemd/user/$u"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now regime-engine-observer.timer regime-engine-analysis.timer
    loginctl enable-linger "$(id -un)" 2>/dev/null || say "NOTE: could not enable linger; the timer runs only while you are logged in"
    say "persistent timer enabled (starts automatically after boot)";;
esac
say "done. Verify with: sh $(dirname "$0")/verify-regime-engine.sh"
