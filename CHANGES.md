# Changes not obvious from the code

- 2026-12-14: Moving from oracle to lithium (Dave, via Maestro). The app now reads PORT (default
  8000; oracle's compose sets 5000), DATA_DIR (log + harvest state; default ./tmp, /data on
  lithium) and sets the 15 s web statement timeout itself (harvest.py opts out), because on
  lithium the web and cron containers share one environment. Timestamps are UTC throughout,
  as lithium's compose runs containers in America/Los_Angeles. /healthz added for lab-health.
- 2026-12-14: oracle's harvests failed Dec 11-13 ("No module named 'jwt'"): fb4b722 added PyJWT
  and rebuilt the web image only. Rebuilt arxiver-cron; the 08:15 UTC run catches up. Any
  requirements change needs both images rebuilt (on lithium both come from one build).
- 2026-12-14: PyJWT 2.9.0 -> 2.15.1. 2.9.0 (copied from another app on Dec 11) had 16 open
  advisories, one critical, several in the JWK-handling paths cf_access uses.
- 2026-12-14: Layout pass for Dave's iPhone Duo (Maestro task iphone-duo-11): folded ~377-466 px
  wide, unfolded ~890x626. Touch vs mouse is chosen with (pointer: coarse)/(hover: hover), not
  width, since the unfolded phone is desktop-wide; touch controls >= 44 px except links inside
  running text; safe-area insets (viewport-fit=cover); tighter header/dialog under 700 px tall;
  "More authors"/"Full abstract" re-checked on width change (fold/unfold is a live resize).
  Checked in Chromium emulation (WebKit spot checks), not on the real phone.
- 2026-12-14: Move, step 1 (test restore) done. Filled lithium's /srv/lab/secrets/arxiver.env
  from oracle's .env (all but DATABASE_URL, plus DATA_DIR=/data; the empty original is
  arxiver.env.bak-20261214). Code at ~arxivapps/arxiver, deployed with sudo lab-app deploy
  arxiver. Dump 15 min (3.6 GB, streamed, nothing written on oracle), restore 10 min. Feeds,
  searches and account/feed checksums match oracle; 84/84 smoke checks pass on lithium;
  Resend accepts sign-in mail from lithium. Undo: sudo lab-app restore puts back the
  pre-restore copy in /srv/lab/backups/pre-restore/; oracle is untouched and still live.
  Cutover: ops/move-to-lithium.sh final, then lab-infra switches the tunnel route.
- 2026-12-14: Move, step 2: oracle's arxiver-cron stopped 08:37Z (undo: docker compose start
  cron). Final copy on lithium matches oracle exactly at 09:06Z (dump 11 min, restore 17 min).
  lab-infra set arxiver-cron's command and the lab-health probe (yap #2840). Route switch
  asked of dave/maestro-admin (yap #2848); oracle serves until then.
- 2026-12-14: oracle's arxiver-cron restarted 09:18Z while the switch waits on maestro-admin, so the
  live site keeps harvesting. At switch time: ops/check-public.sh, then ops/digest.py on both and
  compare "edits" (carry over any account/feed change), then stop oracle's containers, keep the volume.
- 2026-12-18: Move finished. arxiver.lazybrains.com has been served from lithium since 2026-12-17
  06:25Z (route switched by maestro-admin, yap #3344). One account (id 57) was created on oracle
  after the final dump; copied to lithium (no id/email/nickname clash; user_id_seq set to 57), so
  user, feed, subscription, likes and keyword tables now match. ops/check-public.sh: all 10
  checks pass through Cloudflare, including the probe found in lithium's log and a magic-link
  send. Oracle's arxiver, arxiver-cron and arxiver-db are stopped with restart policy "no";
  the arxiver_pgdata volume and this repo are kept until Dave frees them. Undo (no longer
  possible, see the next entry): on oracle, docker update --restart=unless-stopped arxiver
  arxiver-cron arxiver-db && docker compose start, and point the route back to localhost:7854. Removed the 03:00 curl .../update line
  from dave's crontab on oracle (backup in tmp/crontab.bak-20261218). ops/digest.py drops
  PGOPTIONS, which oracle's compose used for the 15 s web timeout and which made its count(*)
  time out. Lithium's database is 15 GB (26 GB on oracle): the restore left the dropped
  tsvector columns and the bloat behind.
- 2026-12-18: Oracle's copy deleted (Dave's decision, done by Maestro's orchestrator): containers
  arxiver, arxiver-cron, arxiver-db, the arxiver_pgdata volume and both images, 27 GB. Before
  that, lithium's editable tables were confirmed identical to oracle's, and lithium's
  /srv/lab/backups/big/arxiver.dump (Dec 17) passed its checksum. Restarting oracle's containers
  no longer works. Recovery is from lithium's nightly dump (restic: NAS and versioned S3, 30
  days), through dave/lab-infra and `sudo -n lab-app restore arxiver`; see CLAUDE.md, Production.
