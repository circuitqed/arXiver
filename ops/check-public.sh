#!/usr/bin/env bash
# After the tunnel switch: check arxiver.lazybrains.com through Cloudflare and prove it is served
# by lithium (a one-off probe string must appear in lithium's access log, not oracle's).
# Run on oracle from /home/projects/arxiver.
set -uo pipefail
U=https://arxiver.lazybrains.com
L=arxivapps@slab-lithium
probe=probe-$(date +%s)-$RANDOM
fail=0
check() {  # check NAME WANT_CODE URL [curl args]
  local name=$1 want=$2 url=$3; shift 3
  local got; got=$(curl -s -o /dev/null -w '%{http_code} %{time_total}s' --max-time 20 "$@" "$url")
  [ "${got%% *}" = "$want" ] && echo "ok   $name: $got" || { echo "FAIL $name: $got (want $want)"; fail=1; }
}
check healthz 200 "$U/healthz?$probe"
sleep 2
if ssh -o BatchMode=yes $L 'sudo -n lab-app logs arxiver 200 web' 2>/dev/null | grep -q "$probe"; then
  echo "ok   served by lithium (probe in lithium's log)"
else
  echo "FAIL probe not in lithium's log"; fail=1
  docker compose logs --tail 200 app 2>/dev/null | grep -q "$probe" && echo "     ...it reached oracle instead"
fi
check latest 200 "$U/latest"
check search 200 "$U/search?q=photon"
id=$(curl -s "$U/latest" | grep -o '/article/[0-9]*' | head -1)
check article 200 "$U$id"
check login 200 "$U/login"
check "google sign-in goes to Access" 302 "$U/login/google"
check "author page needs sign-in" 302 "$U/author/1"
# Magic link: the real form, mailed through Resend to its test address (nobody receives it).
jar=$(mktemp); trap 'rm -f "$jar"' EXIT
csrf=$(curl -s -c "$jar" "$U/login" | grep -o 'name="csrf_token"[^>]*value="[^"]*"' | head -1 | sed 's/.*value="//; s/"$//')
check "magic-link request" 200 "$U/login" -b "$jar" --data-urlencode "csrf_token=$csrf" --data-urlencode "email=delivered@resend.dev"
sleep 2
if ssh -o BatchMode=yes $L 'sudo -n lab-app logs arxiver 100 web' 2>/dev/null | grep -iE "send failed|resend failed|withheld for delivered" | tail -2 | grep -q .; then
  echo "FAIL sign-in mail: see lithium's log"; fail=1
else
  echo "ok   sign-in mail: no send error in lithium's log"
fi
exit $fail
