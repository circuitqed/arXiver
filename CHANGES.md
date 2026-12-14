# Changes not obvious from the code

- 2026-12-14: Moving from oracle to lithium (Dave, via Maestro). The app now reads PORT (default
  8000; oracle's compose sets 5000), DATA_DIR (log + harvest state; default ./tmp, /data on
  lithium) and sets the 15 s web statement timeout itself (harvest.py opts out), because on
  lithium the web and cron containers share one environment. Timestamps are UTC throughout,
  as lithium's compose runs containers in America/Los_Angeles. /healthz added for lab-health.
- 2026-12-14: oracle's harvests failed Dec 11-13 ("No module named 'jwt'"): fb4b722 added PyJWT
  and rebuilt the web image only. Rebuilt arxiver-cron; the 08:15 UTC run catches up. Any
  requirements change needs both images rebuilt (on lithium both come from one build).
