# arXiver

A web application for browsing, searching, and subscribing to arXiv papers. Users can create custom feeds based on keywords and authors, with full-text search powered by PostgreSQL tsvector.

## Tech Stack

- **Runtime**: Python 3.11
- **Framework**: Flask 3.1 with SQLAlchemy 1.4
- **Front end**: server-rendered Jinja, one stylesheet (inlined) and one small plain-JS file; no build step. KaTeX and STIX Two are self-hosted
- **Database**: PostgreSQL (full-text search with tsvector): in production the lab's shared Postgres 17 on lithium; locally the compose file's Postgres 15
- **Auth**: Passwordless magic links (same flow as puzzle-parlor) plus Sign in with Google via Cloudflare Access on `/login/google` only; Flask-Login sessions
- **Container**: Docker. Production runs on slab-lithium in lab-infra's stack (see Production below); the repo's `docker-compose.yml` is for local runs
- **Port**: gunicorn listens on `$PORT`, default 8000 (`gunicorn.conf.py`). On lithium there is no host port; the compose file maps localhost:7854 -> 5000

## Production: slab-lithium

Served from **slab-lithium** since 2026-12-17 06:25Z (yap #3344); before that
it ran on oracle from this repo's compose file. lab-infra (yap `dave/lab-infra`)
owns the platform; this repo owns the app. Cloudflare tunnel route:
`arxiver.lazybrains.com` -> `http://arxiver:8000` (changes go through
`dave/maestro-admin`).

- **Code**: `ssh arxivapps@slab-lithium`, clone at `~/arxiver` (from GitHub
  `circuitqed/arXiver`). The image `lab-arxiver:local` is built from it, so a
  code change needs `git pull` there and then `sudo -n lab-app deploy arxiver`.
  Rebuilding builds both services (`web` and `cron`) from the same image.
- **Commands** (on lithium; `PART` is `web` or `cron`):
  `sudo -n lab-app logs arxiver 200 web`, `sudo -n lab-app restart arxiver cron`,
  `sudo -n lab-app exec arxiver web python ops/digest.py`. `lab-app exec` passes
  stdin through, so `... exec arxiver web python - < script.py` runs a local script
  (it needs `app.app_context().push()`).
- **Settings**: `/srv/lab/secrets/arxiver.env` (the variables in the table
  under Authentication, plus `DATA_DIR=/data`) and `arxiver-db.env`
  (`DATABASE_URL`, host `postgres`). lab-infra owns those files; ask on yap.
- **Data**: `/srv/lab/data/arxiver` mounted at `/data` holds `arxiver.log` and
  `update_state.json`. Containers run as uid 1000 with no capabilities, mem
  2 GB (web) / 1 GB (cron), `TZ=America/Los_Angeles` (the app uses UTC itself).
- **Health**: `/healthz` (runs `SELECT 1`), probed by lab-health.
- **Restore**: `sudo -n lab-app restore arxiver` loads
  `~/arxiver-restore/arxiver.dump` (pg_dump -Fc), saving the current database
  to `/srv/lab/backups/pre-restore/` first. `ops/move-to-lithium.sh` streamed
  oracle's dump there; `ops/check-public.sh` checks the public site end to end
  (healthz probe found in lithium's log, pages, `/login/google` -> Access, a
  magic-link send to Resend's test address).
- **Backups**: lab-infra dumps the database nightly
  (`/srv/lab/backups/big/arxiver.dump`), and restic keeps it on the NAS and in
  S3 (versioned; overwritten or deleted objects kept 30 days). So up to 24 h of
  edits can be lost. arxivapps can't read `/srv/lab/backups`: to recover, ask
  `dave/lab-infra` on yap to put a dump in `~/arxiver-restore/arxiver.dump`,
  then `sudo -n lab-app restore arxiver` (it saves the current database to
  `/srv/lab/backups/pre-restore/` first).
- **No copy on oracle**: Dave had oracle's containers, the `arxiver_pgdata`
  volume and the images removed on 2026-12-18 (27 GB). Lithium's backups are
  the only recovery path; this repo on oracle is just a working copy.

## Development (local, the repo's compose file)

```bash
# Start all services
docker compose up --build

# Start in background
docker compose up -d --build

# View logs
docker compose logs -f app

# Rebuild after code changes
docker compose restart app

# Database shell
docker compose exec db psql -U arxiver arxiver

# Harvest articles from the arXiv OAI-PMH API (own process, see below)
docker compose exec -d cron python /app/harvest.py
```

## Project Structure

```
arxiver/
├── arxiver/                  # Main Flask application package
│   ├── __init__.py          # App factory, extensions setup
│   ├── models.py            # SQLAlchemy models (Article, Author, Feed, User, etc.)
│   ├── views.py             # Route handlers
│   ├── forms.py             # WTForms form classes
│   ├── listing.py           # Picks and loads one page of papers; search
│   ├── feed_index.py        # Precomputed feed membership
│   ├── updater.py           # arXiv OAI-PMH paper fetcher
│   ├── harvest_state.py     # Harvest claim/status (flock + JSON state)
│   ├── magiclink.py         # Magic-link tokens, rate limits, sign-in email
│   ├── mail.py              # Email delivery (console / Resend backends)
│   ├── templates/           # Jinja2 templates
│   └── static/              # CSS, JS, fonts, images
├── config.py                # App configuration (DB URI, mail + auth settings)
├── docker compose.yml       # Docker services (app + postgres)
├── Dockerfile               # Python 3.11 container
├── requirements.txt         # Python dependencies
├── runp.py                  # Production entry point (port 5000)
├── run.py                   # Development entry point (debug mode)
├── manage.py                # Flask-Script manager
├── db_create.py             # Database creation script
├── db_migrate.py            # Database migration script
├── db_upgrade.py            # Database upgrade script
└── start-arxiver.sh         # tmux session launcher
```

## Authentication

Passwordless magic links, ported from puzzle-parlor's `apps/server/src/auth`
so both apps behave the same and send through the same verified Resend
domain (`send.lazybrains.com`).

```
GET  /login          form asking for an email address
POST /login          issues a token, mails the link, always answers
                     "check your email" (no account-enumeration signal)
GET  /auth/verify    redeems the token, creates the account if new,
                     signs the user in, redirects to ?next or /
POST /logout         clears the session
GET  /login/google   Sign in with Google (see below)
GET  /login2         legacy Google path, now redirects to /login
```

**Sign in with Google** uses the lab's usual Cloudflare Access pattern
(`/home/projects/docs/google-login.md`), scoped to the one path: the Access
app `arxiver.lazybrains.com/login/google` (any Google account) does the
Google sign-in, and `cf_access.verified_email` checks the signed
`Cf-Access-Jwt-Assertion` against `CF_ACCESS_AUD` (in `arxiver.env` on lithium). The view then
finds the account by email or creates it, like `/auth/verify`. The rest of
the site is not behind Access. Never trust the plain
`Cf-Access-Authenticated-User-Email` header: other containers on lithium's
`web` network reach `arxiver:8000` without going through Cloudflare. Accounts from the old Google OAuth (no email, Google ID in
`username`) are not matched by this; `merge_user.py` reattaches them.

Properties worth preserving if you touch this:

- The raw token exists only in the emailed URL. `auth_token` stores its
  SHA-256 hash, so a database leak yields no usable links.
- Links live 15 minutes and are single-use. `magiclink.consume` redeems
  them in one `UPDATE ... WHERE used_at IS NULL ... RETURNING`, so two
  simultaneous clicks can't both mint a session.
- `?next=` is confined to relative same-site paths (`//evil.com` is a
  protocol-relative URL and is rejected).
- Rate limits live in the database (5 per IP, 3 per address, per 10
  minutes) rather than process memory, because gunicorn runs 2 workers
  and a per-process bucket would hand out double the allowance.

Environment (`/srv/lab/secrets/arxiver.env` on lithium, `.env` locally):

| Var | Meaning |
| --- | --- |
| `APP_URL` | Public origin used to build the emailed link |
| `EMAIL_BACKEND` | `console` logs the mail (dev), `resend` delivers it |
| `RESEND_API_KEY` | Shared with puzzle-parlor |
| `EMAIL_FROM` | `arXiver <arxiver@send.lazybrains.com>` |
| `SIGNIN_ALLOWLIST` | Comma-separated emails/domains; empty = anyone |
| `COOKIE_SECURE` | `1` by default; set `0` only for plain-http local runs |

A restart does **not** re-read the env file: on lithium use
`sudo -n lab-app deploy arxiver`, locally `docker compose up -d app`.

### Legacy Google accounts

The old OAuth flow stored the Google subject id in `user.username` and
never recorded an email, so pre-existing accounts (and the feeds they
own) can't be matched by address. Signing in with a magic link therefore
creates a fresh account. `merge_user.py` folds an old account's feeds,
subscriptions and likes into the new one (dry-run unless `--commit`):

```bash
docker compose exec app python merge_user.py --list
docker compose exec app python merge_user.py --from 2 --to 1 --commit
```

Dave's own accounts (2 → 1) are already merged; the other 21 legacy rows
still have no email and will strand their feeds until someone maps an
address to each.

Note that rows created before this switch had `active IS NULL`, which
Flask-Login reads as falsy and refuses to sign in without explanation.
The column is backfilled and `User.is_active` now treats only an
explicit `False` as deactivated.

## Harvesting

Harvests run in **their own process**, in the `cron` container -- same image
and code as the app, serving no traffic:

```bash
# on lithium (ssh arxivapps@slab-lithium)
# scheduled: daily at HARVEST_AT (default 08:15 UTC), by ops/harvest-loop.sh
sudo -n lab-app logs arxiver 200 cron

# manually (runs attached; a normal day takes a couple of minutes)
sudo -n lab-app exec arxiver cron python /app/harvest.py
sudo -n lab-app exec arxiver cron python /app/harvest.py --all   # full archive walk

# status (needs UPDATE_TOKEN)
curl -H "X-Update-Token: $UPDATE_TOKEN" https://arxiver.lazybrains.com/update/status
```

Locally the same commands are `docker compose logs -f cron` and
`docker compose exec -d cron python /app/harvest.py`. There is no crontab
entry: the old 03:00 `curl .../update` line on oracle was removed on 2026-12-18.

This is not a stylistic choice. The harvest used to run as a thread spawned
inside a gunicorn worker by `GET /update`. With two sync workers, a harvest
holding the GIL made every request routed to its worker crawl: during the
46-day catch-up in Oct 2026 the home page took 56s and `/about` -- which
touches no database at all -- timed out entirely, so the site served white
pages. `/update` now returns 410 and tells you to use the CLI; only
`/update/status` still answers. Measured during a harvest after the move:
home page 0.65-1.3s, `/about` a few milliseconds.

Two harvests can't overlap: `claim_slot()` takes an flock around
`update_state.json` in `DATA_DIR` (`/data` on lithium, `tmp/` locally). A claim records the pid **and hostname** of its
holder, so a claim whose process died is taken over rather than blocking
forever -- without that, a killed harvest left `running: true` and every
later attempt was refused, which stranded the database 46 days behind while
the scheduler collected 41 consecutive refusals. The hostname matters now
that the claimer is in a different container from the status reader: pids are
per-namespace, so a claim from another host falls back to a 12-hour
wall-clock backstop instead of a meaningless `os.kill` check.

Note that `Synchronization` is only written **after** a full walk completes,
so an interrupted harvest redoes its whole range. Re-running is otherwise
harmless -- articles upsert.

Two things that will mislead you while debugging a harvest:

- **The image has no `ps`** (`python:3.11-slim` ships without procps), so
  `ps ax | grep harvest` reports nothing whether or not the harvest is
  running. Check `/proc/<pid>/cmdline` instead.
- **A slow harvest looks like a dead one.** arXiv throttles OAI-PMH with
  `Retry-After`, so minutes can pass with the article count unchanged. Watch
  `last_seen`-style progress over several minutes before concluding anything.
- `/update/status` read from the **app** container can only report
  `stale: false` for a claim held by the **cron** container until the 12-hour
  backstop, because it can't check another namespace's pid. A new harvest
  still takes the claim over correctly, since that runs in the same container
  as the holder -- so this is a display wart, not an outage. If it ever needs
  to be exact, a Postgres advisory lock (released automatically when the
  holding connection dies, and visible from any container) is the right fix,
  not a heartbeat -- a heartbeat would false-positive during throttling and
  start a second harvest.

## Key Models

- **Article**: arXiv papers with title, abstract, and one full-text search vector
- **Author**: Paper authors with collaboration tracking
- **Feed**: User-created feeds combining keywords and authors
- **Subscription**: User subscriptions to feeds
- **Category**: arXiv categories (e.g., quant-ph, cond-mat)

## Database

PostgreSQL with full-text search (tsvector). ~3.27M articles, ~2.3M authors
and ~15.4M article-author associations; 15 GB on lithium (`article` 13 GB
with indexes). In production it is the
`arxiver` database on lithium's shared Postgres 17 (role `arxiver`). `search_vector` (over
`full_description`) is the only tsvector column, maintained by the
`article_search_vector_trigger`.

### Performance notes

Everything below was measured, not guessed; `pg_stat_user_indexes` and a
SQLAlchemy `after_cursor_execute` hook are the two tools that found all of it.

- **Don't add an index without checking it gets scanned.** 5.8 GB of the
  original 7.3 GB of indexes on `article` had never been scanned once, across
  2.9 billion pkey lookups: seven from `index=True` sprinkled across the
  model, six on tsvector columns nothing queried, and one exact duplicate of
  another. Unused indexes are a write on every harvested row.
- **Benchmark cold, not warm.** This is the mistake that cost the most. The
  table is ~24 GB and cache is a fraction of that, so a reader's first visit
  pays for disk reads (~0.6 ms each) that a benchmark run twice never sees.
  Main's feed query read 27,000 pages: 0.3 s warm, 17 s cold. It was
  misdiagnosed as a slow client connection because every test was warm. The
  page's "Query time" is server time and can't include the network, so if it
  is high, believe it. Use `EXPLAIN (ANALYZE, BUFFERS)` and look at buffers.
- **Feeds are precomputed** in `feed_article` (schema: `ops/feed-index.sql`,
  code and the reasons: `arxiver/feed_index.py`). Anything that changes
  `feedauthors` or `feedkeywords` must call the matching `feed_index` function
  in the same transaction. `feed_index.rebuild(feed_id)` repairs a feed.
- **Search widens by date** (`listing.SEARCH_WINDOWS`) so a common word doesn't
  mean fetching every match. It also allows only bitmap scans; otherwise the
  planner can walk the date index and take 10 s for a rare word.
- **Nothing counts results, and nothing goes past page 100** (`MAX_PAGE`).
  OFFSET reads every row it skips. The old pager linked to the last page, and
  scrapers fetched `/page/306752` and similar 1,314 times in a day at 80 s
  each, which also flushed everyone's data out of cache.
- **Web queries time out after 15 s** (`config.py` passes `statement_timeout`
  in `connect_args`; `WEB_STATEMENT_TIMEOUT_MS` overrides it). Processes that
  set `ARXIVER_HARVEST=1` (the harvest, `ops/digest.py`) are not limited.
  Oracle's compose file also sets `PGOPTIONS` on the app service, which
  `ops/digest.py` removes for itself.
- **Listings load plain dicts** (`listing.papers`), with the first 8 authors
  plus any followed ones. Don't loop over `article.authors`: some papers have
  3,273.
- **Links must be safe to fetch.** Pages prefetch links when you point at them,
  so anything that changes data has to be a POST.
- **Static files** go through `asset()`, which adds a content hash so browsers
  cache them for a year. Files under `/vendor/` need a version in the path.
- **Settings live in `ops/tune-postgres.sql`.** Postgres was on stock defaults;
  `random_page_cost` was 4, a spinning-disk value that costs index scans ~4x
  too high on an SSD-backed host. That file is `ALTER SYSTEM` and was applied
  on oracle only: lithium's shared server is lab-infra's and was on stock
  defaults at the move (2026-12-18).
- **`pool_pre_ping` is on.** Without it a Postgres restart leaves dead
  connections in the pool and the next requests 500.

Dropping a column marks it dropped but does not return its bytes; the ~5.75 GB
the three removed tsvector columns occupy in already-written rows needs a table
rewrite, and with oracle at 84% disk there wasn't room for `VACUUM FULL` on a
26 GB database. The move to lithium did that rewrite as a side effect: pg_dump
copies only live columns and rows, so the restored database is 15 GB and
`article` has no dropped columns. New rows are smaller and three fewer triggers fire per insert.

Connection: `DATABASE_URL` in lithium's `arxiver-db.env` (host `postgres`);
locally `postgresql://arxiver:arxiver@db/arxiver` within the compose network.

## External Access

https://arxiver.lazybrains.com through the Cloudflare tunnel on slab-lithium
(see Production). Only `/login/google` is behind Cloudflare Access.

## Origin

Ported from lithium.lazybrains.com where it ran under Apache/mod_wsgi with Python 3.6. Source repo: https://github.com/circuitqed/arXiver.git
