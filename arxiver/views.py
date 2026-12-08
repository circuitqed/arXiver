__author__ = 'dave'

# Module, not the class: every use in this file is datetime.datetime.*, and
# the old `from datetime import datetime` only worked because the star
# import of .models further down happened to rebind the name to the
# module. Anything at module scope ran before that and broke.
import datetime
import time
import secrets

# How stale User.last_seen may get before we spend a write refreshing it.
LAST_SEEN_INTERVAL = datetime.timedelta(minutes=5)

import psycopg2.errors
from flask import render_template, redirect, flash, url_for, request, g, jsonify, abort, session
from flask_login import login_user, logout_user, current_user, login_required
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from arxiver import app, db, lm, feed_index, google_auth, harvest_state, listing, magiclink

from .forms import AuthorForm, EditForm, FeedForm, MagicLinkForm
from .models import *


@app.errorhandler(404)
def no_found_error(error):
    return render_template('404.html', title='Page not found'), 404


@app.errorhandler(500)
def internal_error(error):
    # Standalone template: base.html needs the database for its navigation,
    # and the database may be what failed.
    db.session.rollback()
    return render_template('error.html', heading='Something went wrong',
                           detail='The error has been logged. Try again in a moment.'), 500


@app.errorhandler(DBAPIError)
def database_error(error):
    if not isinstance(error.orig, psycopg2.errors.QueryCanceled):
        app.logger.exception('database error on %s', request.path)
        return internal_error(error)
    db.session.rollback()
    app.logger.warning('query timed out on %s', request.full_path)
    return render_template('error.html', heading='That took too long',
                           detail='The database stopped before it finished. Try again, '
                                  'or use a more specific search.'), 503


@lm.user_loader
def load_user(id):
    u = User.query.get(int(id))
    # print "load_user: ", u
    return u


_blocked_ua_patterns = None


@app.before_request
def block_abusive_crawlers():
    """Refuse crawlers that ignore robots.txt, before touching the database.

    Registered ahead of before_request so a blocked request costs a dictionary
    lookup rather than a session load, a feed query and a render. Cloudflare
    would be the better place for this -- it would save the bandwidth too --
    but these crawlers are unverified and so absent from its managed bot
    list, and blocking them there needs a custom WAF rule.
    """
    global _blocked_ua_patterns
    if _blocked_ua_patterns is None:
        raw = app.config.get('BLOCKED_USER_AGENTS') or ''
        _blocked_ua_patterns = [p.strip().lower() for p in raw.split(',') if p.strip()]
    if not _blocked_ua_patterns:
        return None
    ua = (request.headers.get('User-Agent') or '').lower()
    for pattern in _blocked_ua_patterns:
        if pattern in ua:
            return ('This crawler is blocked because it does not fetch /robots.txt.\n'
                    'Contact the site owner if you believe this is in error.\n'), 403
    return None


# Deepest page any listing serves. OFFSET has to read and discard every row
# before it, so /page/306752 read nearly the whole 24 GB table: scrapers asked
# for pages like that 1,314 times in one day at 80 s each, which both occupied
# the workers and continually flushed everyone else's data out of the cache.
MAX_PAGE = 100


@app.before_request
def refuse_deep_pages():
    """Answer out-of-range page numbers without touching the database."""
    page = (request.view_args or {}).get('page')
    if page is None:
        page = request.args.get('page', 1, type=int)
    if page < 1:
        abort(404)
    if page > MAX_PAGE:
        return 'Listings stop at page %d. Use search to find older papers.\n' % MAX_PAGE, 410
    return None


@app.before_request
def guard_author_pages():
    """Author pages are for signed-in users only.

    /author/ is disallowed in robots.txt and is where essentially all the
    crawl load lands. It can't be blocked by address or user agent: on
    2026-11-30 a crawl made 20,207 author requests in about 5 minutes from
    about 18,000 addresses with ordinary browser user agents, and put the host
    at load 90. It got past the cookie check that used to be here by forging a
    same-site Referer, so don't exempt requests on anything a client can send.

    Runs before the hooks and views that query the database. Checks the real
    login, not whether a cookie is present: the sign-in form gives anonymous
    visitors a session cookie too. The session is a signed cookie, so this
    makes no database query unless it carries a valid login.
    """
    if not app.config.get('AUTHOR_PAGE_GUARD'):
        return None
    if not request.path.startswith('/author/'):
        return None
    if current_user.is_authenticated:
        return None
    if request.path.endswith('/related'):
        # Fetched by script from an author page; a login page is no use there.
        return 'Sign in to see author pages.\n', 401
    flash('Sign in to see author pages.')
    return redirect(url_for('login', next=request.path))


@app.before_request
def before_request():
    g.user = current_user
    g.start_time = time.time()
#    with open('/home/dave/arXiver/tmp/test.txt','a') as f:
#        f.write(dir(g.user))
    if g.user.is_authenticated:
        # This used to write and commit on every authenticated request, making
        # every page view a write transaction (and WAL traffic) to refresh a
        # timestamp nobody reads at second precision.
        now = datetime.datetime.utcnow()
        if g.user.last_seen is None or now - g.user.last_seen > LAST_SEEN_INTERVAL:
            g.user.last_seen = now
            db.session.add(g.user)


@app.after_request
def after_request(response):
    # g.start_time is missing whenever an earlier before_request short-circuits
    # the request -- the crawler block does exactly that -- and reading it
    # unguarded turned every 403 into a 500.
    start = getattr(g, 'start_time', None)
    diff = int((time.time() - start) * 1000) if start else 0

    if (response.response and response.content_type.startswith("text/html") and response.status_code == 200):
        response.response[0] = response.response[0].replace(b'__EXECUTION_TIME__', str(diff).encode())
        response.headers["content-length"] = len(response.response[0])
    if start:
        response.headers['Server-Timing'] = 'app;dur=%d' % diff
    if request.endpoint == 'static' and response.status_code in (200, 304) and (
            request.args.get('v') or request.path.startswith('/vendor/')):
        # asset() puts a content hash in the URL and /vendor/ paths carry a
        # version, so these never change: the browser need not ask again.
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


@app.teardown_appcontext
def commit_on_success(error=None):
    if error is None:
        db.session.commit()


@app.teardown_request
def shutdown_session(exception=None):
    db.session.remove()


@app.context_processor
def inject_navigation():
    """`nav_feeds()` -> [(id, name)], run only by pages that show it."""
    def nav_feeds():
        if not current_user.is_authenticated:
            return []
        return db.session.execute(
            text("SELECT f.id, f.name FROM subscription s JOIN feed f ON f.id = s.feed_id"
                 " WHERE s.user_id = :u ORDER BY s.id"), {'u': current_user.id}).fetchall()
    return {'nav_feeds': nav_feeds, 'max_page': MAX_PAGE, 'google_enabled': google_auth.enabled()}


def _pager(endpoint, **args):
    """A function from page number to URL; page 1 gets the plain address."""
    def page_url(number):
        return url_for(endpoint, **args, **({'page': number} if number > 1 else {}))
    return page_url


def _allowed_to_sign_in(email):
    """Check the address against SIGNIN_ALLOWLIST. Empty list lets anyone in."""
    raw = (app.config.get('SIGNIN_ALLOWLIST') or '').strip()
    if not raw:
        return True
    domain = email.rsplit('@', 1)[-1]
    for entry in raw.split(','):
        entry = entry.strip().lower()
        if not entry:
            continue
        if entry == email or entry == domain or entry == '@' + domain:
            return True
    return False


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Ask for an email address and mail a sign-in link to it."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    # FlaskForm purely for its CSRF token: without one, any page could make a
    # visitor's browser POST here, mailing a link to an address of the
    # attacker's choosing and burning the visitor's IP against the rate limit.
    form = MagicLinkForm()
    next_url = magiclink.safe_next(request.args.get('next'))

    if form.validate_on_submit():
        email = magiclink.normalize_email(form.email.data)
        next_url = magiclink.safe_next(request.form.get('next')) or next_url
        if not magiclink.valid_email(email):
            flash("That doesn't look like an email address.")
            return render_template('login.html', title='Sign In', form=form,
                                   email=form.email.data, next=next_url)

        ip = magiclink.client_ip(request)
        # Everything below reports the same outcome to the browser. A
        # rate-limited address, one that isn't on the allowlist, and a
        # fresh one all look identical, so the form can't be used to
        # enumerate who has an account here.
        if _allowed_to_sign_in(email) and not magiclink.rate_limited(email, ip):
            magiclink.issue(email, ip, next_url)
        else:
            app.logger.info('sign-in link withheld for %s from %s', email, ip)
        try:
            magiclink.purge_expired()
        except Exception:
            app.logger.exception('auth token purge failed')
        return render_template('login_sent.html', title='Check Your Email', email=email)

    if request.method == 'POST':
        # Only reachable on a stale or missing CSRF token -- the form has no
        # other validators.
        flash('That form had expired. Please try again.')

    return render_template('login.html', title='Sign In', form=form,
                           email='', next=next_url)


@app.route('/login/google', methods=['POST'])
def login_google():
    """Send the browser to Google. A POST so link prefetching can't start it."""
    form = MagicLinkForm()
    if not google_auth.enabled() or not form.validate_on_submit():
        return redirect(url_for('login'))
    return redirect(google_auth.start(session, magiclink.safe_next(request.form.get('next'))))


@app.route('/login/google/callback')
def login_google_callback():
    claims, next_url = google_auth.finish(session, request.args)
    if claims is None:
        if next_url != 'cancelled':
            flash({'expired': 'That Google sign-in had expired. Please try again.',
                   'unverified': 'Google has not verified that email address, so it cannot sign you in here.'
                   }.get(next_url, 'Google sign-in did not complete. Please try again.'))
        return redirect(url_for('login'))

    email = magiclink.normalize_email(claims['email'])
    sub = str(claims['sub'])
    # An account that already uses this address wins. Failing that, a legacy
    # account from the old Google sign-in, which stored only Google's user ID
    # (in `username`) and no email.
    user = User.query.filter(func.lower(User.email) == email).first()
    if user is None:
        user = User.query.filter(User.username == sub, User.email.is_(None)).order_by(User.id).first()
        if user is not None:
            user.email = email
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                user = User.query.filter(func.lower(User.email) == email).first()
    if user is None and not _allowed_to_sign_in(email):
        flash('That address is not allowed to sign in here.')
        return redirect(url_for('login'))
    return _sign_in(user or _create_user(email, claims.get('name')), next_url)


@app.route('/login2')
def login2():
    """Old Google sign-in path -- keep it alive for stale bookmarks."""
    return redirect(url_for('login'))


@app.route('/auth/verify')
def verify():
    """Redeem a magic link: sign the user in, creating the account if new."""
    email, next_url = magiclink.consume(request.args.get('token'))
    if email is None:
        flash('That sign-in link has expired or was already used. Here is a fresh start.')
        return redirect(url_for('login'))

    user = User.query.filter(func.lower(User.email) == email).first()
    return _sign_in(user or _create_user(email), next_url)


def _create_user(email, fullname=None):
    user = User(email=email,
                fullname=fullname or email.split('@')[0],
                nickname=User.make_unique_nickname(email.split('@')[0]),
                active=True,
                role=ROLE_USER)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        # Two sign-ins landing together both miss the SELECT and both
        # insert; the loser trips the unique index on email. That is a
        # successful sign-in, not an error -- read back the winner.
        db.session.rollback()
        user = User.query.filter(func.lower(User.email) == email).first()
    return user


def _sign_in(user, next_url):
    if user is None:
        flash('Could not complete sign in. Please try again.')
        return redirect(url_for('login'))
    if not login_user(user, remember=True):
        # Deactivated account -- the credentials were valid, so say so
        # plainly rather than redirecting to a login page that will keep
        # working and keep failing.
        app.logger.info('sign-in refused for deactivated account %s', user.email)
        flash('That account has been deactivated. Get in touch if that is a surprise.')
        return redirect(url_for('index'))
    flash('Signed in as ' + user.email)
    return redirect(next_url or url_for('index'))


@app.route('/logout', methods=['POST'])
def logout():
    logout_user()
    flash('Signed out.')
    return redirect(url_for('index'))


def _followed():
    return listing.followed_by(current_user.id) if current_user.is_authenticated else ()


def _latest_page(page):
    return render_template('latest.html', title='All of arXiv', page=listing.latest(page, _followed()),
                           page_url=_pager('latest'), active='latest')


def _feed_page(f, page):
    feed_index.ensure(f.id)
    return render_template('feed.html', title=f.name, feed=f, page=listing.feed(f.id, page),
                           page_url=_pager('feed', id=f.id), active=f.id,
                           owns=f.owner_id == current_user.id,
                           author_count=f.authors.count(), keyword_count=len(f.keywords))


@app.route('/')
def index():
    """Your first feed, or everything if you have none."""
    if current_user.is_authenticated:
        first = (Feed.query.join(Subscription).filter(Subscription.user_id == current_user.id)
                 .order_by(Subscription.id).first())
        if first is not None:
            return _feed_page(first, 1)
    return _latest_page(1)


@app.route('/latest')
@app.route('/latest/page/<int:page>')
def latest(page=1):
    return _latest_page(page)


@app.route('/page/<int:page>')
def old_page(page):
    return redirect(url_for('latest', page=page), 301)


@app.route('/search')
def search():
    query = (request.args.get('q') or '').strip()[:200]
    article_id = listing.id_for_arxiv_id(query)
    if article_id is not None:
        return redirect(url_for('article', id=article_id))
    page = request.args.get('page', 1, type=int)
    results = listing.search(parse_search_query(query), page, _followed())
    return render_template('search.html', title=query or 'Search', query=query, page=results,
                           page_url=_pager('search', q=query))


@app.route('/search/<string:query>')
@app.route('/search/<string:query>/page/<int:page>')
def old_search(query, page=1):
    return redirect(url_for('search', q='' if query == 'advanced' else query), 301)


@app.route('/article/<int:id>')
def article(id):
    found = listing.papers([id], _followed(), max_authors=50)
    if not found:
        abort(404)
    return render_template('article.html', title=found[0]['title'], paper=found[0])


@app.route('/user/<nickname>')
@login_required
def user(nickname):
    # This page used to show any account's email address and feeds to any
    # other account. Everything on it is your own business, so it's Settings.
    return redirect(url_for('edit'))


@app.route('/author/<int:id>')
@app.route('/author/<int:id>/page/<int:page>')
def author(id, page=1):
    author = Author.query.filter_by(id=id).first()
    if author is None:
        abort(404)
    return render_template('author.html', title=str(author), author=author,
                           page=listing.author(id, page, _followed()), page_url=_pager('author', id=id))


@app.route('/author/<int:id>/related')
def author_related(id):
    """Collaborators and similar names, fetched when the reader opens them.

    The collaborator count is the expensive part of an author page, and nearly
    all author-page traffic is scrapers that never open it.
    """
    author = Author.query.filter_by(id=id).first()
    if author is None:
        abort(404)
    return render_template('_related.html', collaborators=author.collaborators().limit(12).all(),
                           similar=author.similar_authors().limit(12).all())


@app.route('/autocomplete/author')
@login_required
def autocomplete_author():
    term = (request.args.get('q') or '').strip()
    if not term:
        return jsonify([])
    return jsonify([{'id': a.id, 'label': '%s %s' % (a.forenames or '', a.lastname)}
                    for a in Author.auto_complete_authors(term).limit(8)])


@app.route('/autocomplete/keyword')
@login_required
def autocomplete_keyword():
    term = (request.args.get('q') or '').strip()
    if not term:
        return jsonify([])
    matches = Keyword.query.filter(Keyword.keyword.ilike(like_escape(term) + '%')).limit(8)
    return jsonify([{'label': k.keyword} for k in matches])


def _name_variants(author):
    # A fixed order, so the form's choices are the same when it is submitted.
    return [author] + author.similar_authors().order_by(Author.id).limit(15).all()


@app.route('/follow')
@login_required
def follow_form():
    """The "follow this author" form, as a fragment for the dialog."""
    author = None
    if request.args.get('author_id', type=int):
        author = Author.query.filter_by(id=request.args.get('author_id', type=int)).first()
    elif (request.args.get('name') or '').strip():
        name = request.args['name'].strip()
        author = (Author.query.filter(func.lower(Author.forenames + ' ' + Author.lastname) == name.lower(),
                                      Author.lastname.ilike(like_escape(name.split()[-1]))).first())
        if author is None:
            match = Author.auto_complete_authors(name).first()
            author = match and Author.query.filter_by(id=match.id).first()
    if author is None:
        return render_template('_follow.html', author=None)

    candidates = _name_variants(author)
    feed_id = request.args.get('feed_id', type=int)
    feeds = g.user.feeds.order_by(Feed.id).all()
    if feed_id is None and len(feeds) == 1:
        feed_id = feeds[0].id
    followed = {r[0] for r in db.session.execute(
        text("SELECT fa.author_id FROM feedauthors fa JOIN feed f ON f.id = fa.feed_id"
             " WHERE f.owner_id = :u AND fa.author_id = ANY(:ids)"),
        {'u': current_user.id, 'ids': [a.id for a in candidates]})}
    return render_template('_follow.html', author=author, candidates=candidates, feeds=feeds,
                           feed_id=feed_id, selected=followed | {author.id},
                           titles=listing.recent_titles([a.id for a in candidates]),
                           form=AuthorForm(g.user, candidates))


@app.route('/follow/<int:author_id>', methods=['POST'])
@login_required
def follow(author_id):
    author = Author.query.filter_by(id=author_id).first()
    if author is None:
        abort(404)
    candidates = _name_variants(author)
    form = AuthorForm(g.user, candidates)
    if not form.validate_on_submit():
        return 'Nothing was changed. Reload the page and try again.', 400
    if not form.feeds.data:
        return 'Choose at least one feed.', 400

    wanted = set(form.authors.data)
    for feed_id in form.feeds.data:
        f = _feed_for_write(feed_id)
        current = {r[0] for r in db.session.execute(
            text("SELECT author_id FROM feedauthors WHERE feed_id = :f AND author_id = ANY(:ids)"),
            {'f': feed_id, 'ids': [a.id for a in candidates]})}
        for candidate in candidates:
            if candidate.id in wanted - current:
                f.authors.append(candidate)
            elif candidate.id in current - wanted:
                f.authors.remove(candidate)
        if wanted - current:
            feed_index.add_authors(feed_id, wanted - current)
        if current - wanted:
            feed_index.prune_authors(feed_id, current - wanted)
    db.session.commit()
    return '', 204


def _feed_for_write(feed_id):
    """Return a feed the signed-in user owns, or abort.

    Every feed-mutating endpoint looked its feed up by the id in the request
    body and checked only that the caller was logged in -- so any account
    could edit or delete any other account's feeds. Sign-up is now open to
    anyone who can receive an email, which makes that a much shorter path
    than it was when login required a Google account. 404 rather than 403 so
    the reply doesn't confirm which feed ids exist.
    """
    try:
        feed_id = int(feed_id)
    except (TypeError, ValueError):
        abort(404)
    feed = Feed.query.filter(Feed.id == feed_id).first()
    if feed is None or feed.owner_id != current_user.id:
        abort(404)
    return feed


@app.route('/feed/new', methods=['POST'])
@login_required
def new_feed():
    # POST only. As a link, every prefetch or stray click made another feed,
    # which is where the database's many empty "New Feed"s came from.
    f = Feed(name='New feed')
    g.user.feeds.append(f)
    db.session.add_all([f, Subscription(subscriber=g.user, feed=f)])
    db.session.commit()
    return redirect(url_for('edit_feed', id=f.id))


@app.route('/feed/<int:id>')
@app.route('/feed/<int:id>/page/<int:page>')
@login_required
def feed(id, page=1):
    f = Feed.query.filter_by(id=id).first()
    if f is None or not (f.public or f.owner_id == current_user.id):
        abort(404)
    return _feed_page(f, page)


@app.route('/feed/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_feed(id):
    f = _feed_for_write(id)
    form = FeedForm(obj=f)
    if form.validate_on_submit():
        form.populate_obj(f)
        db.session.commit()
        flash('Feed saved.')
        return redirect(url_for('feed', id=f.id))
    return render_template('edit_feed.html', title='Edit ' + f.name, feed=f, form=form, active=f.id,
                           feed_authors=f.authors.order_by(func.lower(Author.lastname), Author.forenames).all())


@app.route('/feed/<int:id>/delete', methods=['POST'])
@login_required
def delete_feed(id):
    f = _feed_for_write(id)
    if not FeedForm().validate_csrf_only():
        abort(400)
    name = f.name
    for s in Subscription.query.filter(Subscription.feed_id == f.id):
        db.session.delete(s)
    db.session.delete(f)
    db.session.commit()
    flash('Deleted the feed "%s".' % name)
    return redirect(url_for('index'))


# These three take JSON, which a cross-site form can't send.
@app.route('/feed/<int:id>/remove_author', methods=['POST'])
@login_required
def remove_author(id):
    f = _feed_for_write(id)
    author = f.authors.filter(Author.id == request.json.get('author_id')).first()
    if author is not None:
        f.authors.remove(author)
        feed_index.prune_authors(f.id, [author.id])
        db.session.commit()
    return '', 204


@app.route('/feed/<int:id>/remove_keyword', methods=['POST'])
@login_required
def remove_keyword(id):
    f = _feed_for_write(id)
    for keyword in list(f.keywords):
        if keyword.keyword == request.json.get('keyword'):
            f.keywords.remove(keyword)
            feed_index.prune_keyword(f.id, keyword.keyword)
    db.session.commit()
    return '', 204


@app.route('/feed/<int:id>/add_keyword', methods=['POST'])
@login_required
def add_keyword(id):
    f = _feed_for_write(id)
    raw = ' '.join((request.json.get('keyword') or '').split())[:120]
    if not parse_search_query(raw):
        return 'Enter a word or phrase.', 400
    keyword = Keyword.query.filter(func.lower(Keyword.keyword) == raw.lower()).first()
    if keyword is None:
        keyword = Keyword(keyword=raw)
        db.session.add(keyword)
    if keyword not in f.keywords:
        f.keywords.append(keyword)
        feed_index.add_keyword(f.id, keyword.keyword)
    db.session.commit()
    return jsonify(keyword=keyword.keyword)


@app.route('/edit', methods=['GET', 'POST'])
@login_required
def edit():
    form = EditForm(g.user.nickname)
    if form.validate_on_submit():
        g.user.nickname = form.nickname.data
        g.user.fullname = form.fullname.data
        db.session.commit()
        flash('Settings saved.')
        return redirect(url_for('edit'))
    if request.method == 'GET':
        form.nickname.data = g.user.nickname
        form.fullname.data = g.user.fullname
    return render_template('edit.html', title='Settings', form=form)


@app.route('/about')
def about():
    return render_template('about.html', title='About')


@app.route('/update')
@app.route('/update/<string:cmd>')
def update(cmd=''):
    # Header first so the token can stay out of request URLs, which get
    # logged by every proxy in front of this app; the query parameter stays
    # supported for existing callers. compare_digest rather than != so the
    # check doesn't leak the token's prefix through timing.
    expected = app.config.get('UPDATE_TOKEN', '')
    token = request.headers.get('X-Update-Token') or request.args.get('token', '')
    if not expected or not token or not secrets.compare_digest(token, expected):
        abort(403)
    if cmd == 'status':
        # `stale` says whether a 'running' claim is one the next harvest would
        # take over, so a wedged claim is visible without reading the file.
        return jsonify(harvest_state.status())
    # Triggering a harvest over HTTP is gone. It ran the harvest as a thread
    # in a gunicorn worker, which starved request handling badly enough to
    # serve white pages during a long catch-up. Harvests now run in their own
    # process, on a schedule, from the cron container.
    return ('harvests are no longer started over HTTP -- they run in their own '
            'process.\n'
            'scheduled:  daily at HARVEST_AT (default 08:15 UTC) in the cron container\n'
            'manually:   docker compose run --rm --no-deps cron python harvest.py\n'
            'full walk:  docker compose run --rm --no-deps cron python harvest.py --all\n'
            'status:     /update/status\n'), 410
