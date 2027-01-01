#!/bin/sh
# READ-ONLY post-activation verification. Triggers no research cycle, writes nothing (except the optional JSON result), restarts nothing.
#   sh verify-intelligence-dashboard.sh [--release-id ID] [--json PATH]
# Authenticated checks need a token in the environment variable JEV_VERIFY_TOKEN (never stored, never read from /etc/jev/lan.env). Without it the
# authenticated checks are reported as DEGRADED, not as passed.
# Overall: PASS | WARNING | DEGRADED | BLOCKED | FAIL   (exit 0 for PASS/WARNING, 1 otherwise)
set -u
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; JSON=""
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --json) shift; JSON=${1:-};; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
fail=0; degraded=0; warn=0; blocked=0
ok()   { check PASS "$1" "$2"; }
bad()  { check BLOCK "$1" "$2"; fail=$((fail+1)); }
soft() { check WARN "$1" "$2"; warn=$((warn+1)); }
deg()  { check WARN "$1" "$2"; degraded=$((degraded+1)); }
H="Authorization: Bearer ${JEV_VERIFY_TOKEN:-}"
api() { if [ -n "${JEV_VERIFY_TOKEN:-}" ]; then curl --noproxy '*' -sS -m 8 -H "$H" "$BASE_URL$1" 2>/dev/null; else return 1; fi; }
code() { curl --noproxy '*' -sS -m 8 -o /dev/null -w '%{http_code}' ${2:+-H "$2"} "$BASE_URL$1" 2>/dev/null || echo 000; }

# ---- existing infrastructure ----------------------------------------------------------------------------------------------------------
[ "$(code /healthz)" = 200 ] && ok healthz "application healthy" || { check BLOCK healthz "application not answering"; blocked=$((blocked+1)); }
[ "$(code /readyz)" = 200 ] && ok readyz "ready (candle cache warm)" || soft readyz "not ready yet"
c=$(code /api/research/status); case "$c" in 401|403) ok auth_enforced "research API refuses an unauthenticated request ($c)";; 200) bad auth_enforced "research API answered 200 without a token";; *) soft auth_enforced "unexpected status $c";; esac
c=$(code /api/research/risk/summary); case "$c" in 401|403) ok auth_new_routes "new routes are protected ($c)";; 404) bad new_routes "risk route is 404: the new server binary is not running";; 200) bad auth_new_routes "new route answered without a token";; *) soft new_routes "status $c";; esac
if [ -f "$VERIF/report.json" ]; then
  r=$("$PY" -I -c "import json,sys;r=json.load(open(sys.argv[1]));print(r.get('status'),r.get('compromised'))" "$VERIF/report.json" 2>/dev/null || echo "unreadable")
  case "$r" in *True*|*true*) check BLOCK track_a "compromise reported: $r"; blocked=$((blocked+1));; unreadable) soft track_a "report unreadable";; *) ok track_a "verification report: $r";; esac
else soft track_a "no verification report"; fi

# ---- static assets: every chunk the index references must be served --------------------------------------------------------------------
idx=$(curl --noproxy '*' -sS -m 8 "$BASE_URL/" 2>/dev/null || true)
missing=0; total=0
for a in $(printf '%s' "$idx" | grep -o '/dist/[A-Za-z0-9._-]*\.\(js\|css\)' | sort -u); do total=$((total+1)); [ "$(code "$a")" = 200 ] || missing=$((missing+1)); done
if [ "$total" -eq 0 ]; then soft assets "index.html lists no assets"; elif [ "$missing" -eq 0 ]; then ok assets "$total referenced assets served"; else bad assets "$missing of $total referenced assets are not served"; fi
if [ -n "$REL_ID" ] && [ -d "$RELEASES/$REL_ID" ]; then
  [ "$(tree_digest "$APP/web/dist" | cut -c1-12)" != "" ] && ok frontend_installed "web/dist present ($(tree_digest "$APP/web/dist" | cut -c1-12))"
  want=$("$PY" -I -c "import json,sys;m=json.load(open(sys.argv[1]));print(m['server']['hyperliquid-server'] if 'server' in m else m['binary_sha256'])" "$RELEASES/$REL_ID/build-manifest.json" 2>/dev/null)
  [ -n "$want" ] && [ "$want" = "$(sha_of "$APP/hyperliquid-server")" ] && ok binary_installed "running binary is release $REL_ID" || soft binary_installed "installed binary differs from release $REL_ID"
fi

# ---- authenticated: new routes and published data -----------------------------------------------------------------------------------------
if [ -z "${JEV_VERIFY_TOKEN:-}" ]; then deg authenticated "JEV_VERIFY_TOKEN not provided: published data and route contents were NOT verified"; else
  for sec in rehabilitation/summary rehabilitation/status weighting/summary weighting/status risk/summary risk/status execution/summary execution/status regime/summary regime/health fusion/summary leverage/summary decision-evaluation/summary decision-evaluation/lineage replay/summary promotion/summary economics/summary campaign/summary; do
    body=$(api "/api/research/$sec" || true)
    st=$(printf '%s' "$body" | "$PY" -I -c "import json,sys;d=json.load(sys.stdin);f=d.get('freshness') or {};print(d.get('state'),'stale' if f.get('stale') else 'fresh',f.get('generated_at'))" 2>/dev/null || echo "invalid")
    case "$st" in "ok fresh"*) ok "api_$sec" "$st";; "ok stale"*) soft "api_$sec" "$st";; unavailable*|invalid) deg "api_$sec" "$st";; degraded*) deg "api_$sec" "$st (snapshot being republished)";; *) soft "api_$sec" "$st";; esac
  done
  # Every readable publication must read cleanly with the installed binary (read-only; same reader as the server).
  if [ -n "$REL_ID" ] && [ -x "$RELEASES/$REL_ID/research-compat" ]; then
    if "$RELEASES/$REL_ID/research-compat" -dir "$RUNTIME/publish" >/dev/null 2>&1 || "$RELEASES/$REL_ID/research-compat" -dir "$RUNTIME" >/dev/null 2>&1; then ok publication_compat "research-compat: every readable publication reads cleanly"; else soft publication_compat "research-compat reported problems; run it for the section list"; fi
  fi
  # The dashboard counts must equal what the engine itself published (read from the same directory, read-only).
  for pair in "rehabilitation:summary:monitored_models:rehabilitation" "risk:summary:counts.opportunities:risk-intelligence" "execution:summary:opportunities.total:execution-intelligence" "regime:summary:evidence_classes.PROSPECTIVE:regime"; do
    IFS=: read -r feat sec path dir <<EOP
$pair
EOP
    f="$RUNTIME/$dir/$sec.json"; [ -f "$f" ] || continue
    api_v=$(api "/api/research/$feat/$sec" | "$PY" -I -c "import json,sys;d=json.load(sys.stdin)['data'];p=sys.argv[1].split('.');
for k in p: d=d.get(k) if isinstance(d,dict) else None
print(d)" "$path" 2>/dev/null)
    file_v=$("$PY" -I -c "import json,sys;d=json.load(open(sys.argv[1]))['data'];p=sys.argv[2].split('.')
for k in p: d=d.get(k) if isinstance(d,dict) else None
print(d)" "$f" "$path" 2>/dev/null)
    [ -n "$api_v" ] && [ "$api_v" = "$file_v" ] && ok "match_$feat" "$path = $api_v (API equals the published file)" || soft "match_$feat" "API says '$api_v', file says '$file_v' (a new publication may have landed between the two reads)"
  done
fi

# ---- engines untouched ------------------------------------------------------------------------------------------------------------------------
if [ -n "$REL_ID" ] && [ -f "$BACKUPS/$REL_ID/integrity-before.txt" ]; then
  now_i=$(mktemp)
  { printf 'window=%s\n' "$(sha_of "$VERIF/window.json")"; printf 'crontab=%s\n' "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"; printf 'user_units=%s\n' "$(ls -1 "$DASH_HOME/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
    for r in $ENGINE_ROOTS; do printf 'engine_%s=%s\n' "$r" "$(readlink "$DASH_HOME/$r/current" 2>/dev/null || echo none)"; done
    for d in $ENGINE_DIRS; do printf 'reports_%s=%s\n' "$d" "$([ -f "$RUNTIME/$d/manifest.json" ] && echo present || echo absent)"; done; } > "$now_i"
  if cmp -s "$BACKUPS/$REL_ID/integrity-before.txt" "$now_i"; then ok engines_untouched "Track A window file, crontab, user units and the five engine releases are identical to before"; else bad engines_untouched "something outside the dashboard changed: $(diff "$BACKUPS/$REL_ID/integrity-before.txt" "$now_i" | tr '\n' ' ')"; fi
  rm -f "$now_i"
else soft engines_untouched "no integrity baseline for this release id"; fi
if command -v systemctl >/dev/null; then systemctl --user is-active --quiet weighting-observer.timer 2>/dev/null && ok timers "weighting observer timer active" || soft timers "weighting-observer.timer not active (transient timers are lost on reboot)"; fi

overall=PASS
[ "$warn" -gt 0 ] && overall=WARNING
[ "$degraded" -gt 0 ] && overall=DEGRADED
[ "$fail" -gt 0 ] && overall=FAIL
[ "$blocked" -gt 0 ] && overall=BLOCKED
if [ -n "$JSON" ]; then
  "$PY" -I - "$CHECKS" "$overall" "$REL_ID" > "$JSON" <<'PYEOF'
import json, sys, time
rows = [l.rstrip("\n").split("\t", 2) for l in open(sys.argv[1]) if l.strip()]
print(json.dumps({"overall": sys.argv[2], "release_id": sys.argv[3], "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checks": [{"level": a, "name": b, "detail": c} for a, b, c in rows]}, indent=2))
PYEOF
fi
printf '%s\n' "$overall"
case "$overall" in PASS|WARNING) exit 0;; *) exit 1;; esac
