CREATE TABLE assignment_media (
 assignment_id TEXT NOT NULL REFERENCES assignments(id), position INTEGER NOT NULL, asset_id TEXT NOT NULL REFERENCES assets(id),
 PRIMARY KEY(assignment_id,position), UNIQUE(assignment_id,asset_id)
);
CREATE TABLE carousel_containers (
 job_id TEXT NOT NULL REFERENCES jobs(id), position INTEGER NOT NULL, external_id TEXT NOT NULL,
 PRIMARY KEY(job_id,position)
);
