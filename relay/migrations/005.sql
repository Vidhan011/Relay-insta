CREATE TABLE voice_profiles(
    id TEXT PRIMARY KEY,
    handle TEXT NOT NULL UNIQUE COLLATE NOCASE,
    account_id TEXT REFERENCES accounts(id),
    brand_id TEXT REFERENCES brands(id),
    display_name TEXT NOT NULL,
    bio TEXT NOT NULL DEFAULT '',
    niche TEXT NOT NULL,
    voice TEXT NOT NULL,
    audience TEXT NOT NULL,
    content_types TEXT NOT NULL DEFAULT '["photo"]',
    hashtag_groups TEXT NOT NULL DEFAULT '{}',
    keywords TEXT NOT NULL DEFAULT '[]',
    ai_label INTEGER NOT NULL DEFAULT 1,
    disclosure TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE narratives(
    id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES voice_profiles(id),
    theme TEXT NOT NULL,
    description TEXT NOT NULL,
    key_messages TEXT NOT NULL,
    beats TEXT NOT NULL,
    posts_completed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK(status IN ('Active','Completed','Retired')),
    created TEXT NOT NULL
);
CREATE INDEX narratives_profile ON narratives(profile_id,status);
CREATE TABLE studio_drafts(
    id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES voice_profiles(id),
    narrative_id TEXT REFERENCES narratives(id),
    beat_index INTEGER NOT NULL,
    beat TEXT NOT NULL,
    format TEXT NOT NULL,
    caption TEXT NOT NULL,
    hashtags TEXT NOT NULL,
    image_prompt TEXT NOT NULL,
    slides TEXT NOT NULL DEFAULT '[]',
    call_to_action TEXT NOT NULL DEFAULT '',
    alt_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('Draft','Creative','Rejected')),
    asset_id TEXT REFERENCES assets(id),
    campaign_id TEXT REFERENCES campaigns(id),
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX studio_drafts_profile ON studio_drafts(profile_id,created);
CREATE TABLE studio_tasks(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('next','redraft')),
    profile_id TEXT NOT NULL REFERENCES voice_profiles(id),
    draft_id TEXT REFERENCES studio_drafts(id),
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('Queued','Running','Done','Failed')),
    error TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX studio_tasks_status ON studio_tasks(status,created);
ALTER TABLE assets ADD COLUMN alt_text TEXT NOT NULL DEFAULT '';
ALTER TABLE assets ADD COLUMN ai_generated INTEGER NOT NULL DEFAULT 0;
ALTER TABLE connections ADD COLUMN refresh_after TEXT;
ALTER TABLE connections ADD COLUMN refreshed TEXT;
ALTER TABLE connections ADD COLUMN refresh_error TEXT
