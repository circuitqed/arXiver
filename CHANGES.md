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
