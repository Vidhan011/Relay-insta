CREATE TABLE agents (
 id TEXT PRIMARY KEY, account_id TEXT NOT NULL UNIQUE REFERENCES accounts(id), identity TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'ready', token_budget INTEGER NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE intel_runs (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL, budget INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0,
 token_budget INTEGER NOT NULL, tokens INTEGER NOT NULL DEFAULT 0, max_turns INTEGER NOT NULL, clock INTEGER NOT NULL DEFAULT 0,
 created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE intel_members (
 run_id TEXT REFERENCES intel_runs(id), agent_id TEXT REFERENCES agents(id), tokens INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(run_id,agent_id)
);
CREATE TABLE intel_posts (
 id TEXT PRIMARY KEY, run_id TEXT REFERENCES intel_runs(id), agent_id TEXT REFERENCES agents(id), campaign_id TEXT REFERENCES campaigns(id),
 asset_id TEXT REFERENCES assets(id), source_job TEXT UNIQUE REFERENCES jobs(id), title TEXT NOT NULL, caption TEXT NOT NULL,
 analysis TEXT, created TEXT NOT NULL
);
CREATE TABLE intel_threads (
 id TEXT PRIMARY KEY, environment TEXT NOT NULL, run_id TEXT REFERENCES intel_runs(id), post_id TEXT REFERENCES intel_posts(id),
 account_id TEXT REFERENCES accounts(id), channel TEXT NOT NULL, reference TEXT, participant TEXT, title TEXT NOT NULL,
 created TEXT NOT NULL, UNIQUE(account_id,channel,reference)
);
CREATE TABLE intel_messages (
 id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES intel_threads(id), agent_id TEXT REFERENCES agents(id),
 external_id TEXT, kind TEXT NOT NULL, direction TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL, created TEXT NOT NULL,
 UNIQUE(thread_id,external_id)
);
CREATE INDEX idx_intel_messages ON intel_messages(thread_id,created,id);
CREATE TABLE intel_tasks (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES intel_runs(id), post_id TEXT NOT NULL REFERENCES intel_posts(id),
 agent_id TEXT NOT NULL REFERENCES agents(id), thread_id TEXT NOT NULL DEFAULT '', phase TEXT NOT NULL, turn INTEGER NOT NULL DEFAULT 0,
 state TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, lease TEXT, claim TEXT, output TEXT,
 created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(post_id,agent_id,thread_id,phase,turn)
);
CREATE INDEX idx_intel_work ON intel_tasks(state,created);
CREATE TABLE intel_memory (
 id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(id), run_id TEXT REFERENCES intel_runs(id), post_id TEXT REFERENCES intel_posts(id),
 kind TEXT NOT NULL, topic TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX idx_intel_memory ON intel_memory(agent_id,run_id,created);
CREATE TABLE intel_edges (
 id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES intel_runs(id), source TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL,
 weight INTEGER NOT NULL DEFAULT 1, updated TEXT NOT NULL, UNIQUE(run_id,source,target,kind)
);
CREATE TABLE intel_knowledge (
 id TEXT PRIMARY KEY, environment TEXT NOT NULL, run_id TEXT REFERENCES intel_runs(id), post_id TEXT REFERENCES intel_posts(id),
 category TEXT NOT NULL, topic TEXT NOT NULL, text TEXT NOT NULL, provenance TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE intel_observations (
 id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id), job_id TEXT REFERENCES jobs(id), scope TEXT NOT NULL,
 object_key TEXT NOT NULL, format TEXT, metric TEXT NOT NULL, value REAL, state TEXT NOT NULL, reason TEXT, observed TEXT NOT NULL
);
CREATE INDEX idx_intel_observations ON intel_observations(account_id,scope,object_key,metric,observed);
CREATE TABLE intel_sync (
 account_id TEXT REFERENCES accounts(id), mode TEXT, state TEXT NOT NULL, due TEXT NOT NULL, lease TEXT, claim TEXT,
 error TEXT, updated TEXT NOT NULL, PRIMARY KEY(account_id,mode)
);
