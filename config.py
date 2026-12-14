import os
basedir = os.path.abspath(os.path.dirname(__file__))

CSRF_ENABLED = True
# Fail closed rather than fall back. The old default ('dev-secret-key-change-me')
# is in the public repo, and a session cookie signed with a known key is a
# forgeable login -- an unset env var would have silently downgraded auth to
# nothing. Debug runs still get a throwaway key so `python run.py` works.
SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if os.environ.get('FLASK_DEBUG') == '1':
        SECRET_KEY = 'dev-only-insecure-key'
    else:
        raise RuntimeError(
            'SECRET_KEY is not set. Set it in .env (openssl rand -hex 32); '
            'refusing to start with a publicly-known default.')

SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', "postgresql://arxiver:arxiver@db/arxiver")
SQLALCHEMY_TRACK_MODIFICATIONS = False

# Check a pooled connection is still alive before handing it to a request.
# Without this, anything that drops the server's connections -- a Postgres
# restart, a network blip -- leaves dead connections in the pool and the next
# requests fail until it cycles. Costs one trivial round-trip per checkout.
SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True}

# Web queries give up after this long: no page a person is waiting for is
# still useful after 15 s, and a runaway one holds a worker and floods the
# cache. The harvest sets ARXIVER_HARVEST=1 before importing the app, and
# gets no limit. (On oracle PGOPTIONS in docker-compose did this; lithium's
# web and cron containers share one environment, so it lives here now.)
if os.environ.get('ARXIVER_HARVEST') != '1':
    _timeout = int(os.environ.get('WEB_STATEMENT_TIMEOUT_MS', '15000'))
    SQLALCHEMY_ENGINE_OPTIONS['connect_args'] = {'options': '-c statement_timeout=%d' % _timeout}

# Writable folder for the app log and the harvest state file, shared by the
# web and cron containers. On lithium that is the /data volume.
DATA_DIR = os.environ.get('DATA_DIR', os.path.join(basedir, 'tmp'))

ARTICLES_PER_PAGE = 20

# administrator list
ADMINS = ['admin@lazybrains.com']

DEBUG_TB_INTERCEPT_REDIRECTS = False

UPDATE_TOKEN = os.environ.get('UPDATE_TOKEN', '')

# --- Magic-link sign-in -------------------------------------------------
# Public origin, used to build the link that goes in the email. Must be
# the address the user actually browses to, not the container's.
APP_URL = os.environ.get('APP_URL', 'http://localhost:7854')

# Sign in with Google via Cloudflare Access, beside the magic links. The
# Access app covers only arxiver.lazybrains.com/login/google; this is its AUD
# tag (cf-access-add --list / docs/google-login.md). Unset hides the button.
CF_ACCESS_AUD = os.environ.get('CF_ACCESS_AUD', '')

# 'console' writes the mail to the app log (dev); 'resend' delivers it.
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'console')
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
EMAIL_FROM = os.environ.get('EMAIL_FROM', 'arXiver <arxiver@send.lazybrains.com>')

# Crawlers refused outright, as case-insensitive substrings of the User-Agent.
# These two never fetch /robots.txt -- verified in the access log -- while
# between them accounting for most of the traffic and server time on this
# site, all of it walking /author/. Crawlers that do read robots.txt
# (Claude-SearchBot, Reflectionbot) are deliberately not listed: they backed
# off on their own once robots.txt existed.
BLOCKED_USER_AGENTS = os.environ.get('BLOCKED_USER_AGENTS', 'ShapBot,ExaSearchBot')

# Author pages need a sign-in: they are disallowed in robots.txt, but crawlers
# ignore that and take the site down. Set to 0 to make them public again.
AUTHOR_PAGE_GUARD = os.environ.get('AUTHOR_PAGE_GUARD', '1') == '1'

# Optional gate on who may sign in. Comma-separated; entries are either a
# full address (dave@example.com) or a bare domain (stanford.edu) which
# matches anything at it. Empty means anyone with a working mailbox --
# which is what Google sign-in allowed before.
SIGNIN_ALLOWLIST = os.environ.get('SIGNIN_ALLOWLIST', '')

# The session cookie carries the login. Sessions last a browser session
# unless "remember me" is ticked, in which case the remember cookie runs
# for 90 days.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = os.environ.get('COOKIE_SECURE', '1') == '1'
REMEMBER_COOKIE_HTTPONLY = True
REMEMBER_COOKIE_SAMESITE = 'Lax'
REMEMBER_COOKIE_SECURE = os.environ.get('COOKIE_SECURE', '1') == '1'
REMEMBER_COOKIE_DURATION = 90 * 24 * 60 * 60
