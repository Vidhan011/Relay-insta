# Relay on Railway

Run a single replica with a persistent volume at `/data`. The Docker command detects Railway and starts `relay.cloud`. It prepares the volume, drops privileges to the relay user, initializes SQLite, and supervises the web and worker processes. Keep service sleeping disabled for background scheduling. Keep a single replica while using SQLite and local media.

## Production setup

- Set `PORT=8765`, `RAILWAY_RUN_UID=0` for initial volume ownership, `RELAY_REQUIRE_AUTH=1`, and `RELAY_SECURE_COOKIE=1`.
- Generate separate random values for `RELAY_ACCESS_PASSWORD` and `RELAY_SESSION_KEY` (at least 32 characters). Keep them in Railway service variables. Rotate both together to invalidate existing sessions.
- Set `VITE_RELAY_ENV=live` before building and `RELAY_SEED_DEMO=0` to start empty. Keep `META_LIVE_ENABLED=0` until publishing is explicitly configured. The dashboard environment selector does not enable publishing.
- Set `BROWSERLESS_TOKEN`, a stable Fernet `META_TOKEN_KEY`, and `ANTHROPIC_API_KEY`. The image uses Playwright to connect to Browserless Cloud. No local browser installation is required.
- Use a Railway HTTPS domain targeting the configured port. Verify that `/api/v1/health` returns 200, unauthenticated `/api/v1/campaigns` returns 401, and authenticated `/api/v1/analytics/overview?environment=live` reports a recent worker heartbeat.

## Updates

Verify the target with `railway status`. Deploy from a clean source directory using `railway up --service relay --environment production --detach --json`. Check that exact deployment ID with `railway deployment list --service relay --environment production --json`, then repeat the HTTP checks. Back up the volume before schema changes.

## Account setup

Follow the [Browserless account guide](instagram.md). Verify one profile before using **Verify all**. Keep a copy of the database and media before migrating. Confirm worker state under **Settings** and review queued jobs before enabling live publishing.

## Operations and recovery

The authenticated endpoint `/api/v1/operations/status` returns the worker heartbeat, snapshot count, latest snapshot date and unresolved post count. See Settings for the same indicators. The worker takes an integrity-checked SQLite snapshot daily in UTC under `/data/snapshots` on Railway. It keeps seven dates. Snapshots contain encrypted connection records. Keep the corresponding encryption key secure and separate. The snapshots do not include media or protect against volume loss.

The one-time local recovery archive at `data/cloud-recovery/history.zip` captures the imported live campaign history and media, excluding sessions and credentials. This is not a rolling backup. To reproduce it from a local source, run `python scripts/cloud_history.py export data NEW.zip` with a fresh filename. To restore, initialize a fresh, empty database with the same schema and demo seeding disabled, stop the workers, then run `META_LIVE_ENABLED=0 python scripts/cloud_history.py restore /path/to/data NEW.zip`. Confirm integrity and counts before restarting. The utility disconnects account records, blocks unsent jobs, removes pending comment approvals and pauses running campaigns.
