#!/usr/bin/env python
"""Print a summary of the database to compare two copies of it, e.g. oracle's and lithium's.

    python ops/digest.py [--before 'YYYY-MM-DD HH:MM'] > digest.json

Row counts, newest article, each feed's first page and a few searches' first
pages as arXiv IDs, with a timing per query (timings are not compared). With
--before, articles created after that day are left out of the listings, so two
copies taken a harvest apart still compare equal. arXiv announces papers days after
their creation date, so the cutoff must be a week or so before either copy's newest.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["ARXIVER_HARVEST"] = "1"   # an ops tool: no web statement timeout
os.environ.pop("PGOPTIONS", None)     # oracle's compose set the 15 s timeout here instead

from sqlalchemy import text

from arxiver import app, db, listing
from arxiver.models import parse_search_query

SEARCHES = ['photon', 'spin-orbit', 'transmon qubit', 'Floquet', 'dark matter', 'superconducting resonator']
EDITABLE = {
    'user': 'SELECT concat_ws(\'|\', id, fullname, nickname, email, active, role) FROM "user"',
    'feed': 'SELECT f::text FROM feed f',
    'subscription': 'SELECT s::text FROM subscription s',
    'feedauthors': 'SELECT t::text FROM feedauthors t',
    'feedkeywords': 'SELECT t::text FROM feedkeywords t',
    'feedcategories': 'SELECT t::text FROM feedcategories t',
    'keyword': 'SELECT t::text FROM keyword t',
    'articlelikes': 'SELECT t::text FROM articlelikes t',
}
TABLES = ['article', 'author', 'articlesauthors', 'articlescategories', 'feed', 'feed_article',
          'feedauthors', 'feedkeywords', 'subscription', '"user"', 'synchronization']


def timed(fn, *args):
    t = time.time()
    out = fn(*args)
    return out, round((time.time() - t) * 1000)


def main(argv):
    before = argv[argv.index('--before') + 1] if '--before' in argv else None
    q = lambda sql, **kw: db.session.execute(text(sql), kw).scalar()
    out = {'counts': {}, 'feeds': {}, 'searches': {}, 'ms': {}}
    with app.app_context():
        for t in TABLES:
            out['counts'][t] = q('SELECT count(*) FROM %s' % t)
        out['newest_article'] = str(q('SELECT max(created) FROM article'))
        # What people edit. A difference after a move means someone changed something on the
        # old copy after the final dump. (last_seen is left out: every visit moves it.)
        out['edits'] = {t: q("SELECT md5(coalesce(string_agg(r, ',' ORDER BY r), '')) FROM (%s) x(r)" % sql)
                        for t, sql in EDITABLE.items()}
        cut = " AND a.created <= :b" if before else ""
        for (fid,) in db.session.execute(text('SELECT id FROM feed ORDER BY id')):
            ids, ms = timed(lambda: [r[0] for r in db.session.execute(text(
                "SELECT a.arxiv_id FROM feed_article fa JOIN article a ON a.id = fa.article_id"
                " WHERE fa.feed_id = :f" + cut + " ORDER BY fa.created DESC, fa.article_id DESC LIMIT 20"),
                {'f': fid, 'b': before})])
            out['feeds'][fid] = ids
            out['ms']['feed %d' % fid] = ms
        for s in SEARCHES:
            page, ms = timed(listing.search, parse_search_query(s), 1)
            out['ms']['search ' + s] = ms
            if before:
                # The same ranking as listing.search, but blind to anything newer than the cutoff.
                ids = [r[0] for r in db.session.execute(text(
                    "SELECT arxiv_id FROM article WHERE search_vector @@ to_tsquery(:q) AND created <= :b"
                    " ORDER BY created DESC, id DESC LIMIT 20"), {'q': parse_search_query(s), 'b': before})]
            else:
                ids = [p['arxiv_id'] for p in page.papers]
            out['searches'][s] = ids
    json.dump(out, sys.stdout, indent=1, sort_keys=True)


if __name__ == '__main__':
    main(sys.argv[1:])
