CREATE TABLE engagement_posts(
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    media_id TEXT NOT NULL,
    owned INTEGER NOT NULL DEFAULT 1,
    caption TEXT NOT NULL DEFAULT '',
    permalink TEXT,
    posted TEXT,
    watched INTEGER NOT NULL DEFAULT 0,
    auto_reply INTEGER NOT NULL DEFAULT 0,
    instructions TEXT NOT NULL DEFAULT '',
    daily_cap INTEGER NOT NULL DEFAULT 20,
    last_checked TEXT,
    created TEXT NOT NULL,
    UNIQUE(account_id, media_id)
);
CREATE TABLE engagement_items(
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES engagement_posts(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL CHECK(kind IN ('reply','comment')),
    comment_id TEXT,
    comment_user TEXT NOT NULL DEFAULT '',
    comment_text TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    tone TEXT NOT NULL DEFAULT '',
    flag TEXT NOT NULL DEFAULT 'none',
    status TEXT NOT NULL CHECK(status IN ('Drafting','Pending','Approved','Sending','Sent','Failed','Skipped')),
    auto INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    external_id TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE UNIQUE INDEX engagement_reply_once ON engagement_items(account_id, comment_id) WHERE kind='reply';
CREATE INDEX engagement_items_status ON engagement_items(status, updated)
