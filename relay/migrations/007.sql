CREATE TABLE chat_threads (id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE chat_turns (
 id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES chat_threads(id), prompt TEXT NOT NULL,
 asset_id TEXT REFERENCES assets(id), state TEXT NOT NULL, output TEXT, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX chat_turn_queue ON chat_turns(state,created);
CREATE TABLE chat_actions (
 id TEXT PRIMARY KEY, turn_id TEXT NOT NULL REFERENCES chat_turns(id), ordinal INTEGER NOT NULL,
 kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, output TEXT,
 UNIQUE(turn_id,ordinal)
);
CREATE TABLE account_preferences (
 account_id TEXT PRIMARY KEY REFERENCES accounts(id), persona TEXT NOT NULL, interests TEXT NOT NULL,
 audience TEXT NOT NULL, social_group TEXT NOT NULL, post_minutes INTEGER NOT NULL, reply_minutes INTEGER NOT NULL
);
CREATE TABLE account_cooldowns (
 account_id TEXT NOT NULL REFERENCES accounts(id), kind TEXT NOT NULL, acted_at TEXT NOT NULL,
 PRIMARY KEY(account_id,kind)
);
