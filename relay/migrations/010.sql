ALTER TABLE story_agents ADD COLUMN mode TEXT NOT NULL DEFAULT 'claude' CHECK(mode IN ('claude','template'));
