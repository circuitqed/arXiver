"""Precomputed feed membership.

A feed is "papers by these authors, plus papers matching these keywords".
Working that out on each view meant finding all ~15,000 matches of a big feed,
scattered over a 24 GB table, to show the newest few: 27,000 random page
reads, 17 s when they weren't cached and 0.3 s when they were. Benchmarks run
back to back only ever saw the second number.

feed_article holds the answer instead, ordered by date, so showing a page is a
short index scan. It is kept current at the three points it can change: after
a harvest (catch_up_all), when a feed gains an author or keyword (add_*), and
when it loses one (prune_*). All of it runs in the caller's transaction, so an
edit and its effect on the feed commit together.
"""
from sqlalchemy import text

from arxiver import db

# Matches of feed :f among articles newer than :after. An empty :q is a valid
# tsquery that matches nothing.
_MATCHES = """
    SELECT aa.article_id FROM articlesauthors aa
      JOIN feedauthors fa ON fa.author_id = aa.author_id
     WHERE fa.feed_id = :f AND aa.article_id > :after
    UNION
    SELECT id FROM article
     WHERE id > :after AND search_vector @@ to_tsquery(:q)
"""

_INSERT = """
    INSERT INTO feed_article (feed_id, article_id, created)
    SELECT :f, a.id, a.created FROM article a WHERE a.id IN (%s)
    ON CONFLICT DO NOTHING
"""

# Drops candidates that nothing left in the feed still matches.
_PRUNE = """
    DELETE FROM feed_article f
     WHERE f.feed_id = :f AND f.article_id IN (%s)
       AND NOT EXISTS (SELECT 1 FROM articlesauthors aa
                         JOIN feedauthors fa ON fa.author_id = aa.author_id
                        WHERE fa.feed_id = :f AND aa.article_id = f.article_id)
       AND NOT EXISTS (SELECT 1 FROM article a
                        WHERE a.id = f.article_id AND a.search_vector @@ to_tsquery(:q))
"""

_BY_AUTHORS = "SELECT article_id FROM articlesauthors WHERE author_id = ANY(:authors)"
_BY_KEYWORD = "SELECT id FROM article WHERE search_vector @@ to_tsquery(:kw)"


def _run(sql, **params):
    return db.session.execute(text(sql), params)


def _begin(feed_id):
    """Flush pending edits and serialise changes to one feed's rows."""
    db.session.flush()
    # A large feed's first build is the one legitimately slow query a web
    # request makes; it applies to this transaction only.
    _run("SET LOCAL statement_timeout = '120s'")
    _run("SELECT pg_advisory_xact_lock(7854, :f)", f=feed_id)


def _tsquery(feed_id):
    from arxiver.models import parse_search_query
    rows = _run("SELECT k.keyword FROM keyword k JOIN feedkeywords fk ON fk.keyword_id = k.id"
                " WHERE fk.feed_id = :f", f=feed_id)
    parsed = [parse_search_query(r[0]) for r in rows]
    return ' | '.join('(%s)' % p for p in parsed if p)


def _extend(feed_id, after):
    newest = _run("SELECT coalesce(max(id), 0) FROM article").scalar()
    if newest > after:
        _run(_INSERT % _MATCHES, f=feed_id, after=after, q=_tsquery(feed_id))
    _run("INSERT INTO feed_index (feed_id, through_id) VALUES (:f, :n)"
         " ON CONFLICT (feed_id) DO UPDATE SET through_id = excluded.through_id",
         f=feed_id, n=newest)


def rebuild(feed_id):
    _begin(feed_id)
    _run("DELETE FROM feed_article WHERE feed_id = :f", f=feed_id)
    _extend(feed_id, 0)


def catch_up(feed_id):
    """Add papers harvested since this feed was last brought up to date."""
    _begin(feed_id)
    through = _run("SELECT through_id FROM feed_index WHERE feed_id = :f", f=feed_id).scalar()
    _extend(feed_id, through or 0)


def catch_up_all():
    for feed_id in [r[0] for r in _run("SELECT id FROM feed ORDER BY id").fetchall()]:
        catch_up(feed_id)
        db.session.commit()


def ensure(feed_id):
    """Build a feed that has never been indexed; otherwise one key lookup."""
    if _run("SELECT 1 FROM feed_index WHERE feed_id = :f", f=feed_id).scalar() is None:
        rebuild(feed_id)
        db.session.commit()


def add_authors(feed_id, author_ids):
    _begin(feed_id)
    _run(_INSERT % _BY_AUTHORS, f=feed_id, authors=list(author_ids))


def prune_authors(feed_id, author_ids):
    _begin(feed_id)
    _run(_PRUNE % _BY_AUTHORS, f=feed_id, authors=list(author_ids), q=_tsquery(feed_id))


def add_keyword(feed_id, keyword):
    from arxiver.models import parse_search_query
    _begin(feed_id)
    _run(_INSERT % _BY_KEYWORD, f=feed_id, kw=parse_search_query(keyword))


def prune_keyword(feed_id, keyword):
    from arxiver.models import parse_search_query
    _begin(feed_id)
    _run(_PRUNE % _BY_KEYWORD, f=feed_id, kw=parse_search_query(keyword), q=_tsquery(feed_id))
