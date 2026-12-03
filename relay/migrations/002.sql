ALTER TABLE connections ADD COLUMN login_method TEXT NOT NULL DEFAULT 'instagram';
ALTER TABLE connections ADD COLUMN business_id TEXT;
ALTER TABLE connections ADD COLUMN config_id TEXT;
