#!/bin/sh
# READ-ONLY preflight for the consolidated intelligence dashboard release. Writes nothing except an optional JSON result; starts, stops and restarts nothing.
#   sh preflight-intelligence-dashboard.sh [--release-id ID] [--json PATH]
# Result (last line of stdout and the JSON): SAFE_TO_STAGE | SAFE_TO_BUILD | SAFE_TO_ACTIVATE | ACTIVATION_REQUIRES_REVIEW | ACTIVATION_BLOCKED
# A successful build is never treated as proof that activation is safe: activation has its own gates (Track A window, candle window, health, integrity).
set -u
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; JSON=""
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --json) shift; JSON=${1:-};; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done

[ "$(id -u)" -ne 0 ] && check PASS user "running as $(id -un), not root" || check BLOCK user "must not run as root"
check INFO utc "$(date -u -d "@$(now_epoch)" +%FT%TZ 2>/dev/null || date -u +%FT%TZ)"

# ---- application and working tree -----------------------------------------------------------------------------------------
[ -d "$APP" ] && check PASS app "application directory $APP" || check BLOCK app "application directory $APP not found"
if [ -d "$APP/.git" ] && command -v git >/dev/null; then
  rev=$(git -C "$APP" rev-parse --short HEAD 2>/dev/null || echo unknown)
  dirty=$(git -C "$APP" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  check INFO app_revision "$rev"
  [ "$dirty" = 0 ] && check PASS worktree "clean" || check WARN worktree "$dirty path(s) differ from HEAD; the release is staged beside the tree and never resets it"
fi
[ -x "$APP/hyperliquid-server" ] && check PASS binary "present ($(sha_of "$APP/hyperliquid-server" | cut -c1-12))" || check BLOCK binary "$APP/hyperliquid-server missing or not executable"
[ -s "$APP/web/dist/index.html" ] && check PASS frontend "web/dist present" || check BLOCK frontend "web/dist/index.html missing"

# ---- service health (read-only HTTP) -----------------------------------------------------------------------------------------------
if command -v curl >/dev/null; then
  curl --noproxy '*' -fsS -m 4 "$BASE_URL/healthz" >/dev/null 2>&1 && check PASS health "$BASE_URL/healthz" || check BLOCK health "$BASE_URL/healthz not answering"
  curl --noproxy '*' -fsS -m 4 "$BASE_URL/readyz" >/dev/null 2>&1 && check PASS ready "$BASE_URL/readyz" || check WARN ready "$BASE_URL/readyz not ready"
else check WARN health "curl not available"; fi

# ---- resources -----------------------------------------------------------------------------------------------------------------------
free_mb=$(df -Pm "$LAB" 2>/dev/null | awk 'NR==2{print $4}'); free_mb=${free_mb:-0}
[ "$free_mb" -ge 3072 ] && check PASS disk "${free_mb} MB free" || check BLOCK disk "only ${free_mb} MB free (3072 MB required for a staged release plus backups)"
mem_mb=$(awk '/MemAvailable/{printf "%d", $2/1024}' /proc/meminfo 2>/dev/null); mem_mb=${mem_mb:-0}
[ "$mem_mb" -ge 1200 ] && check PASS memory "${mem_mb} MB available" || check WARN memory "only ${mem_mb} MB available; building needs about 1200 MB"
cpus=$(nproc 2>/dev/null || echo 1); load=$(cut -d' ' -f1 /proc/loadavg 2>/dev/null || echo 0)
awk -v l="$load" -v c="$cpus" 'BEGIN{exit !(l < 0.75*c)}' && check PASS load "load $load on $cpus CPUs" || check WARN load "load $load on $cpus CPUs is high; do not build now"

# ---- Track A and verification --------------------------------------------------------------------------------------------------
if [ -f "$VERIF/window.json" ]; then check PASS window_file "$VERIF/window.json present (sha $(sha_of "$VERIF/window.json" | cut -c1-12))"; else check WARN window_file "no verification window file"; fi
if [ -f "$VERIF/report.json" ]; then
  rep=$("$PY" -I -c "import json,sys;r=json.load(open(sys.argv[1]));print(r.get('status',''),'|',r.get('compromised'),'|',(r.get('latest') or {}).get('changed_files'))" "$VERIF/report.json" 2>/dev/null || echo "unreadable")
  case "$rep" in *"| True |"*|*"| true |"*) check BLOCK verification "integrity compromise reported: $rep";; unreadable) check WARN verification "report.json unreadable";; *) check PASS verification "$rep";; esac
else check WARN verification "no verification report"; fi
if trackA_active; then check WARN track_a_window "observation window active until $TRACKA_END; activation needs review (a restart can delay candle observations)"; else check PASS track_a_window "observation window ended ($TRACKA_END)"; fi
candle_window_ok && check PASS candle_window "inside the safe restart window of the 4h candle" || check WARN candle_window "outside the safe restart window (+35 min to -10 min of a 4h candle close); activation must wait"

# ---- existing research engines and their reporting directories (read-only) -------------------------------------------------------
for d in $ENGINE_DIRS; do
  p="$RUNTIME/$d"
  if [ -f "$p/manifest.json" ]; then
    age=$(( $(now_epoch) - $(stat -c %Y "$p/manifest.json" 2>/dev/null || echo 0) ))
    lim=1800; [ "$d" = regime ] && lim=20400     # regime labels change once per 4h candle
    [ "$age" -le "$lim" ] && check PASS "reports_$d" "manifest ${age}s old" || check WARN "reports_$d" "manifest ${age}s old (stale; the dashboard will say so)"
  elif [ -d "$p" ]; then check WARN "reports_$d" "directory exists but no manifest yet"
  else check WARN "reports_$d" "directory missing: that engine's pages will show 'not published' (optional)"; fi
done
for r in $ENGINE_ROOTS; do
  [ -L "$DASH_HOME/$r/current" ] && check INFO "engine_$r" "release $(basename "$(readlink "$DASH_HOME/$r/current")")" || check INFO "engine_$r" "no current release link (not installed here)"
done
for t in $PROTECTED; do [ -e "$DASH_HOME/$t" ] || check INFO "protected_$t" "absent here (nothing to preserve)"; done
if command -v systemctl >/dev/null; then
  n=$(systemctl --user list-timers --all --no-legend 2>/dev/null | wc -l | tr -d ' ')
  check INFO timers "$n user timers present (never modified by this release)"
fi

# ---- release inputs -------------------------------------------------------------------------------------------------------------------------
staged=0
if [ -n "$REL_ID" ] && [ -d "$RELEASES/$REL_ID" ]; then
  check PASS release "release $REL_ID found"
  [ -x "$RELEASES/$REL_ID/hyperliquid-server" ] && [ -s "$RELEASES/$REL_ID/web/dist/index.html" ] && staged=1
  if [ -f "$RELEASES/$REL_ID/build-manifest.json" ]; then
    want=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['binary_sha256'])" "$RELEASES/$REL_ID/build-manifest.json" 2>/dev/null)
    have=$(sha_of "$RELEASES/$REL_ID/hyperliquid-server")
    [ -n "$want" ] && [ "$want" = "$have" ] && check PASS release_binary "digest matches the build manifest" || { staged=0; check BLOCK release_binary "binary digest does not match its build manifest"; }
  fi
else [ -n "$REL_ID" ] && check WARN release "release $REL_ID not staged yet"; fi

# ---- decision --------------------------------------------------------------------------------------------------------------------------------
block=$(count_level BLOCK); warn=$(count_level WARN)
status=ACTIVATION_BLOCKED
if [ "$block" -eq 0 ]; then
  status=SAFE_TO_STAGE
  grep -q "^WARN	memory	" "$CHECKS" || grep -q "^WARN	load	" "$CHECKS" || status=SAFE_TO_BUILD
  if [ "$staged" -eq 1 ]; then
    status=SAFE_TO_ACTIVATE
    grep -q "^WARN	candle_window	" "$CHECKS" && status=ACTIVATION_BLOCKED
    if [ "$status" != ACTIVATION_BLOCKED ]; then
      grep -q "^WARN	track_a_window	" "$CHECKS" && status=ACTIVATION_REQUIRES_REVIEW
      grep -q "^WARN	worktree	" "$CHECKS" && status=ACTIVATION_REQUIRES_REVIEW
      grep -q "^WARN	verification	" "$CHECKS" && status=ACTIVATION_REQUIRES_REVIEW
      grep -q "^WARN	ready	" "$CHECKS" && status=ACTIVATION_REQUIRES_REVIEW
    fi
  fi
fi
if [ -n "$JSON" ]; then
  "$PY" -I - "$CHECKS" "$status" "$REL_ID" > "$JSON" <<'PYEOF'
import json, sys, time
rows = [l.rstrip("\n").split("\t", 2) for l in open(sys.argv[1]) if l.strip()]
print(json.dumps({"status": sys.argv[2], "release_id": sys.argv[3], "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "checks": [{"level": a, "name": b, "detail": c} for a, b, c in rows]}, indent=2))
PYEOF
fi
printf '%s\n' "$status"
case "$status" in SAFE_TO_STAGE|SAFE_TO_BUILD|SAFE_TO_ACTIVATE) exit 0;; ACTIVATION_REQUIRES_REVIEW) exit 2;; *) exit 3;; esac
