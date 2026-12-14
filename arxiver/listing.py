"""Pages of papers, as plain data for the templates.

Each listing is two steps: pick one page of article ids from an index, then
load just those papers. Nothing here counts a whole result set -- fetching one
extra id says whether there is an older page, which is all the pager needs.
"""
import datetime
import re

from sqlalchemy import text

from arxiver import ARTICLES_PER_PAGE, db

# Search looks at recent papers first and widens only if that doesn't fill the
# page. Ordering every match by date means visiting every match -- 94,000 pages
# of the table for "photon" (2.7 s warm) -- whereas intersecting the text and
# date indexes visits only the recent ones (25-125 ms).
SEARCH_WINDOWS = (21, 180, 1500, None)

ARXIV_ID = re.compile(
    r'^(?:arxiv:)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?$', re.I)


class Page:
    def __init__(self, papers, number, has_older):
        self.papers = papers
        self.number = number
        self.has_older = has_older

    @property
    def days(self):
        """[(date, [papers])], in order."""
        days = []
        for paper in self.papers:
            if not days or days[-1][0] != paper['created']:
                days.append((paper['created'], []))
            days[-1][1].append(paper)
        return days


def _ids(sql, number, **params):
    params.update(limit=ARTICLES_PER_PAGE + 1, offset=(number - 1) * ARTICLES_PER_PAGE)
    return [r[0] for r in db.session.execute(text(sql + " LIMIT :limit OFFSET :offset"), params)]


def _page(ids, number, followed=()):
    return Page(papers(ids[:ARTICLES_PER_PAGE], followed), number, len(ids) > ARTICLES_PER_PAGE)


def followed_by(user_id):
    """Everyone followed in any of this user's feeds."""
    return [r[0] for r in db.session.execute(
        text("SELECT DISTINCT fa.author_id FROM feedauthors fa JOIN feed f ON f.id = fa.feed_id"
             " WHERE f.owner_id = :u"), {'u': user_id})]


def latest(number, followed=()):
    return _page(_ids("SELECT id FROM article ORDER BY created DESC, id DESC", number),
                 number, followed)


def feed(feed_id, number):
    followed = [r[0] for r in db.session.execute(
        text("SELECT author_id FROM feedauthors WHERE feed_id = :f"), {'f': feed_id})]
    ids = _ids("SELECT article_id FROM feed_article WHERE feed_id = :f"
               " ORDER BY created DESC, article_id DESC", number, f=feed_id)
    return _page(ids, number, followed)


def author(author_id, number, followed=()):
    ids = _ids("SELECT a.id FROM articlesauthors aa JOIN article a ON a.id = aa.article_id"
               " WHERE aa.author_id = :a ORDER BY a.created DESC, a.id DESC", number, a=author_id)
    return _page(ids, number, followed)


def search(tsquery, number, followed=()):
    if not tsquery:
        return Page([], number, False)
    # Postgres can't estimate how many rows a prefix match hits, and when it
    # guesses high it walks the date index checking papers one at a time --
    # 10 s for "fluxonium". Leaving it only bitmap scans makes it use the text
    # index every time.
    for setting in ('enable_indexscan', 'enable_indexonlyscan', 'enable_seqscan'):
        db.session.execute(text("SET LOCAL %s = off" % setting))
    ids = []
    for days in SEARCH_WINDOWS:
        where, params = "search_vector @@ to_tsquery(:q)", {'q': tsquery}
        if days:
            where += " AND created > :since"
            params['since'] = datetime.datetime.utcnow().date() - datetime.timedelta(days=days)
        ids = _ids("SELECT id FROM article WHERE %s ORDER BY created DESC, id DESC" % where,
                   number, **params)
        if len(ids) > ARTICLES_PER_PAGE:
            break
    for setting in ('enable_indexscan', 'enable_indexonlyscan', 'enable_seqscan'):
        db.session.execute(text("SET LOCAL %s = on" % setting))
    return _page(ids, number, followed)


def id_for_arxiv_id(query):
    """The article id if `query` is an arXiv identifier we have, else None."""
    match = ARXIV_ID.match(query.strip())
    if not match:
        return None
    return db.session.execute(text("SELECT id FROM article WHERE arxiv_id = :a"),
                              {'a': match.group(1)}).scalar()


def papers(ids, followed=(), max_authors=8):
    """Load papers in the order given.

    Only the first few authors are fetched, plus any the reader follows
    wherever they fall in the list: collaboration papers here have up to
    3,273, and the followed name is the reason the paper is being shown.
    """
    if not ids:
        return []
    followed = set(followed)
    rows = db.session.execute(text("""
        SELECT id, arxiv_id, title, abstract, comments, created, updated, doi, journalref,
               right(full_description, 200) AS tail
          FROM article WHERE id = ANY(:ids)"""), {'ids': ids}).mappings()
    found = {}
    for row in rows:
        paper = dict(row, authors=[], author_count=0)
        # The harvester ends full_description with the categories as arXiv
        # lists them, primary first. The category join table has no order.
        paper['categories'] = paper.pop('tail').rsplit('\n', 1)[-1].split()
        found[paper['id']] = paper

    authors = db.session.execute(text("""
        SELECT x.article_id, x.rank, x.total, au.id, au.forenames, au.lastname
          FROM (SELECT article_id, author_id,
                       row_number() OVER (PARTITION BY article_id ORDER BY position) AS rank,
                       count(*) OVER (PARTITION BY article_id) AS total
                  FROM articlesauthors WHERE article_id = ANY(:ids)) x
          JOIN author au ON au.id = x.author_id
         WHERE x.rank <= :shown OR x.author_id = ANY(:followed)
         ORDER BY x.article_id, x.rank"""),
        {'ids': ids, 'shown': max_authors, 'followed': list(followed)})
    for article_id, rank, total, author_id, forenames, lastname in authors:
        paper = found[article_id]
        paper['author_count'] = total
        paper['authors'].append({
            'id': author_id,
            'name': ('%s %s' % (forenames or '', lastname or '')).strip(),
            'followed': author_id in followed,
            # Authors were skipped between this one and the previous one shown.
            'gap': rank != paper.get('last_rank', 0) + 1,
        })
        paper['last_rank'] = rank
    return [found[i] for i in ids if i in found]


def recent_titles(author_ids, each=3):
    """{author_id: [title]} -- enough to tell people with similar names apart."""
    titles = {i: [] for i in author_ids}
    for author_id, title in db.session.execute(text("""
        SELECT w.id, t.title FROM unnest(CAST(:ids AS int[])) AS w(id)
         CROSS JOIN LATERAL (
               SELECT a.title FROM articlesauthors aa JOIN article a ON a.id = aa.article_id
                WHERE aa.author_id = w.id ORDER BY a.created DESC LIMIT :each) t"""),
            {'ids': list(author_ids), 'each': each}):
        titles[author_id].append(title)
    return titles
