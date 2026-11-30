-- Precomputed feed membership (see arxiver/feed_index.py). Safe to re-run:
--     docker compose exec -T db psql -U arxiver arxiver < ops/feed-index.sql
CREATE TABLE IF NOT EXISTS feed_article (
    feed_id    integer NOT NULL REFERENCES feed(id) ON DELETE CASCADE,
    article_id integer NOT NULL,
    created    date    NOT NULL,
    PRIMARY KEY (feed_id, article_id)
);
CREATE INDEX IF NOT EXISTS ix_feed_article_recent
    ON feed_article (feed_id, created DESC, article_id DESC);

CREATE TABLE IF NOT EXISTS feed_index (
    feed_id    integer PRIMARY KEY REFERENCES feed(id) ON DELETE CASCADE,
    through_id integer NOT NULL   -- articles up to this id have been considered
);

-- Lets "newest papers" page through an index in a stable order.
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_article_created_id ON article (created, id);
