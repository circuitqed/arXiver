"""Sign in with Google through Cloudflare Access -- the lab's usual pattern.

See /home/projects/docs/google-login.md. An Access app covers only the path
/login/google, so the rest of the site stays public. Cloudflare does the
Google sign-in there and forwards the request with a signed token in
Cf-Access-Jwt-Assertion. We verify that token rather than trusting the plain
email header, which anything reaching port 7854 directly could forge.
"""
import jwt

from arxiver import app

TEAM = 'https://lazybrains.cloudflareaccess.com'
_jwks = jwt.PyJWKClient(TEAM + '/cdn-cgi/access/certs', cache_keys=True)


def enabled():
    return bool(app.config.get('CF_ACCESS_AUD'))


def verified_email(headers):
    """The email from a valid Access token, or None."""
    token = headers.get('Cf-Access-Jwt-Assertion')
    if not token or not enabled():
        return None
    try:
        key = _jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=['RS256'], issuer=TEAM,
                            audience=app.config['CF_ACCESS_AUD'])
    except Exception as e:
        app.logger.warning('Cloudflare Access token rejected: %s', e)
        return None
    return claims.get('email') or None
