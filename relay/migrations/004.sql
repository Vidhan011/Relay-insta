ALTER TABLE jobs ADD COLUMN publish_started INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attempts ADD COLUMN diagnostics TEXT;
CREATE TABLE media_fetches (
    id INTEGER PRIMARY KEY,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL,
    status INTEGER NOT NULL,
    requester TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE INDEX media_fetches_request ON media_fetches(request_key,id);
