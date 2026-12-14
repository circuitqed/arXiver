import hashlib
import os
import re

from flask import Flask
from markupsafe import Markup
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from config import ARTICLES_PER_PAGE
from flask_migrate import Migrate

app = Flask(__name__, static_url_path='')
app.config.from_object('config')
db = SQLAlchemy(app)
migrate = Migrate(app, db)

lm = LoginManager()
lm.login_view = 'login'
lm.init_app(app)
lm.login_message = 'Sign in to do that.'


_asset_hashes = {}


def asset(path):
    """URL of a static file, with a content hash so it can be cached forever."""
    if path not in _asset_hashes:
        with open(os.path.join(app.static_folder, path), 'rb') as f:
            _asset_hashes[path] = hashlib.sha256(f.read()).hexdigest()[:10]
    return '/%s?v=%s' % (path, _asset_hashes[path])


def _load_css():
    """The stylesheet, inlined into every page: a few KB compressed, and it
    saves the first visit a round trip before anything can be drawn."""
    with open(os.path.join(app.static_folder, 'css', 'arxiver.css')) as f:
        css = re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S)
    css = re.sub(r"url\('/([^']+)'\)", lambda m: "url('%s')" % asset(m.group(1)), css)
    return Markup(re.sub(r'\s*\n\s*', '', css))


def longdate(value):
    return '%s %d %s' % (value.strftime('%A'), value.day, value.strftime('%B %Y'))


def dashes(value):
    """TeX's -- and --- between words, as the dashes they stand for."""
    return re.sub(r'(?<=\w)(---?)(?=\w)', lambda m: '\u2014' if len(m.group(1)) == 3 else '\u2013', value or '')


app.jinja_env.filters['dashes'] = dashes
app.jinja_env.filters['longdate'] = longdate
app.jinja_env.globals.update(asset=asset, inline_css=_load_css())

if not app.debug:
    import logging
    from logging.handlers import RotatingFileHandler

    try:
        file_handler = RotatingFileHandler(os.path.join(app.config['DATA_DIR'], __name__ + '.log'),
                                           'a', 1 * 1024 * 1024, 10)
    except OSError:
        file_handler = logging.StreamHandler()   # no writable folder: the container log
    file_handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'))
    app.logger.setLevel(logging.INFO)
    file_handler.setLevel(logging.INFO)

    app.logger.addHandler(file_handler)
    app.logger.info(__name__ + ' startup')

from arxiver import models
from arxiver.updater import Updater
from arxiver import views
