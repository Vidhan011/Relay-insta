-- Preserve job references while removing the one-post-per-account constraint.
PRAGMA defer_foreign_keys=ON;
CREATE TEMP TABLE previous_assignments AS SELECT * FROM assignments;
DROP TABLE assignments;
CREATE TABLE assignments(id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES runs(id),campaign_id TEXT NOT NULL REFERENCES campaigns(id),account_id TEXT NOT NULL REFERENCES accounts(id),asset_id TEXT NOT NULL REFERENCES assets(id),fee INTEGER NOT NULL,format TEXT NOT NULL,scheduled TEXT NOT NULL);
INSERT INTO assignments SELECT * FROM previous_assignments;
DROP TABLE previous_assignments;
CREATE INDEX assignments_run ON assignments(run_id,scheduled);
CREATE TABLE story_agents(
 campaign_id TEXT REFERENCES campaigns(id) ON DELETE CASCADE,
 kind TEXT CHECK(kind IN ('post','comment')),
 instructions TEXT NOT NULL,
 PRIMARY KEY(campaign_id,kind)
);
CREATE TABLE story_posts(
 id TEXT PRIMARY KEY,
 campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
 account_id TEXT NOT NULL REFERENCES accounts(id),
 asset_id TEXT REFERENCES assets(id),
 caption TEXT NOT NULL,
 due TEXT,
 agent INTEGER NOT NULL,
 created TEXT NOT NULL
);
CREATE INDEX story_campaign ON story_posts(campaign_id);
CREATE TABLE story_links(
 assignment_id TEXT PRIMARY KEY REFERENCES assignments(id) ON DELETE CASCADE,
 post_id TEXT NOT NULL REFERENCES story_posts(id) ON DELETE CASCADE
);
CREATE TABLE story_comments(
 id TEXT PRIMARY KEY,
 campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
 post_id TEXT REFERENCES story_posts(id) ON DELETE CASCADE,
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE,
 message TEXT NOT NULL,
 due TEXT,
 approved INTEGER NOT NULL DEFAULT 0,
 agent INTEGER NOT NULL,
 item_id TEXT UNIQUE REFERENCES engagement_items(id) ON DELETE CASCADE,
 created TEXT NOT NULL,
 CHECK((post_id IS NULL) != (job_id IS NULL))
);
CREATE INDEX story_due ON story_comments(approved,item_id,due);
