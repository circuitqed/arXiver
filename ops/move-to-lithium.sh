#!/usr/bin/env bash
# Copy arxiver's database from oracle to lithium and check the copy. Run on oracle, from
# /home/projects/arxiver. Needs ssh to arxivapps@slab-lithium (sudo lab-app).
#
#   ops/move-to-lithium.sh test    oracle stays live, cron included; listings compared up to
#                                  ten days ago, since oracle may harvest meanwhile
#   ops/move-to-lithium.sh final   stops oracle's cron first (refuses while a harvest runs),
#                                  then everything must match exactly
#   ... --no-dump                  reuse the dump already on lithium
#
# The web app on oracle keeps serving throughout. Anything a person changes on oracle after
# the dump shows up in the final comparison's "edits" (accounts, feeds, follows), and again
# if you rerun `ops/digest.py` on both after the tunnel switch.
set -euo pipefail
mode=${1:?usage: ops/move-to-lithium.sh test|final [--no-dump]}
L=arxivapps@slab-lithium
cd "$(dirname "$0")/.."
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
say() { echo "[$(date -u +%T)] $*"; }

if [ "$mode" = final ]; then
  if grep -q '"running": true' tmp/update_state.json 2>/dev/null; then
    say "a harvest is running on oracle; wait for it to finish"; exit 1
  fi
  docker compose stop cron 2>&1 | tail -1
  say "oracle's cron stopped (start again: docker compose start cron)"
  before=""
else
  before="--before $(date -u -d '10 days ago' +%F)"
fi

if [[ " $* " != *" --no-dump "* ]]; then
  say "dump: oracle -> $L:~/arxiver-restore/arxiver.dump"
  docker compose exec -T db pg_dump -U arxiver -Fc arxiver \
    | ssh -o BatchMode=yes $L 'cat > ~/arxiver-restore/arxiver.dump.part && mv ~/arxiver-restore/arxiver.dump.part ~/arxiver-restore/arxiver.dump && ls -l ~/arxiver-restore/arxiver.dump'
fi

say "restore on lithium (lab-app saves lithium's current database first)"
ssh -o BatchMode=yes $L 'sudo -n lab-app restore arxiver' 2>&1 | tail -25

say "compare"
# lab-app has just restarted lithium's containers: give the web app a moment, and retry.
digest_lithium() { ssh -o BatchMode=yes $L "sudo -n lab-app exec arxiver web python ops/digest.py $before" > "$work/lithium.json" 2>"$work/lithium.err"; }
for i in 1 2 3 4 5 6; do digest_lithium && break; sleep 10; done || { tail -5 "$work/lithium.err"; exit 1; }
docker compose exec -T app python ops/digest.py $before > "$work/oracle.json" 2>"$work/oracle.err" || { tail -5 "$work/oracle.err"; exit 1; }
python3 - "$work/oracle.json" "$work/lithium.json" "$mode" <<'PY'
import json, sys
o, l, mode = json.load(open(sys.argv[1])), json.load(open(sys.argv[2])), sys.argv[3]
bad = []
for part in ('edits', 'feeds', 'searches') + (('counts', 'newest_article') if mode == 'final' else ()):
    if o[part] != l[part]:
        diff = [k for k in o[part] if o[part].get(k) != l[part].get(k)] if isinstance(o[part], dict) else [part]
        bad.append('%s differ: %s' % (part, diff))
print('counts oracle  ', o['counts'])
print('counts lithium ', l['counts'])
slow = lambda d: sorted(d['ms'].items(), key=lambda x: -x[1])[:3]
print('slowest oracle ', slow(o))
print('slowest lithium', slow(l))
print('\n'.join(bad) if bad else 'MATCH: %d feeds, %d searches, %d edit tables' % (len(o['feeds']), len(o['searches']), len(o['edits'])))
sys.exit(1 if bad else 0)
PY
