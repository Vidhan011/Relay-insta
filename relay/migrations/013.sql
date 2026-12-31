ALTER TABLE accounts ADD COLUMN posts_synced_at TEXT;
ALTER TABLE accounts ADD COLUMN posts_sync_error TEXT;
ALTER TABLE accounts ADD COLUMN posts_sync_count INTEGER;
