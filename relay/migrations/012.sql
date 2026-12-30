ALTER TABLE connections ADD COLUMN cloud_id TEXT;
ALTER TABLE connections ADD COLUMN cloud_name TEXT;
CREATE UNIQUE INDEX cloud_profile_owner ON connections(cloud_id);
CREATE UNIQUE INDEX cloud_name_owner ON connections(cloud_name);
UPDATE accounts SET status='Review' WHERE environment='live' AND status='Ready';
