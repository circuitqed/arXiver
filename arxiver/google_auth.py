"""Sign in with Google (OpenID Connect, authorization-code flow).

Runs beside the magic links, not instead of them. Plain `requests`, no OAuth
library: the flow is two redirects and one POST.

The ID token comes straight from Google's token endpoint over TLS, so per
OIDC Core 3.1.3.7 its signature need not be checked; we still check the
audience, issuer, expiry and nonce.
"""
import base64
import json
import secrets
import time
from urllib.parse import urlencode

import requests

from arxiver import app

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
ISSUERS = ('https://accounts.google.com', 'accounts.google.com')


def enabled():
    return bool(app.config.get('GOOGLE_CLIENT_ID') and app.config.get('GOOGLE_CLIENT_SECRET'))


def redirect_uri():
    return app.config['APP_URL'].rstrip('/') + '/login/google/callback'


def start(session, next_url):
    """Remember state, nonce and destination in the session; return Google's URL."""
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    session['google_oauth'] = {'state': state, 'nonce': nonce, 'next': next_url}
    return AUTH_URL + '?' + urlencode({
        'client_id': app.config['GOOGLE_CLIENT_ID'],
        'redirect_uri': redirect_uri(),
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': state,
        'nonce': nonce,
        'prompt': 'select_account',
    })


def finish(session, args):
    """Check the callback and return (claims, next_url), or (None, reason)."""
    pending = session.pop('google_oauth', None)
    if not pending or not args.get('state') or not secrets.compare_digest(args['state'], pending['state']):
        return None, 'expired'
    if args.get('error') or not args.get('code'):
        return None, 'cancelled'

    resp = requests.post(TOKEN_URL, timeout=10, data={
        'code': args['code'],
        'client_id': app.config['GOOGLE_CLIENT_ID'],
        'client_secret': app.config['GOOGLE_CLIENT_SECRET'],
        'redirect_uri': redirect_uri(),
        'grant_type': 'authorization_code',
    })
    if resp.status_code != 200:
        app.logger.warning('google token exchange failed: %s %s', resp.status_code, resp.text[:200])
        return None, 'failed'

    try:
        payload = resp.json()['id_token'].split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    except Exception:
        app.logger.exception('google id_token unreadable')
        return None, 'failed'

    if (claims.get('aud') != app.config['GOOGLE_CLIENT_ID']
            or claims.get('iss') not in ISSUERS
            or claims.get('exp', 0) < time.time()
            or claims.get('nonce') != pending['nonce']
            or not claims.get('sub')):
        app.logger.warning('google id_token rejected: aud/iss/exp/nonce mismatch')
        return None, 'failed'
    if not claims.get('email') or claims.get('email_verified') is not True:
        return None, 'unverified'
    return claims, pending.get('next')
