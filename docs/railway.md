# Relay on Railway

Run a single replica with a persistent volume at `/data`. The Docker command detects Railway and starts `relay.cloud`. It prepares the volume, drops privileges to the relay user, initializes SQLite, and supervises the web and worker processes. Keep service sleeping disabled for background scheduling. Keep a single replica while using SQLite and local media.

## Production setup

- Set `PORT=8765`, `RAILWAY_RUN_UID=0` for initial volume ownership, `RELAY_REQUIRE_AUTH=1`, and `RELAY_SECURE_COOKIE=1`.
- Generate separate random values for `RELAY_ACCESS_PASSWORD` and `RELAY_SESSION_KEY` (at least 32 characters). Keep them in Railway service variables. Rotate both together to invalidate existing sessions.
- Set `VITE_RELAY_ENV=live` before building and `RELAY_SEED_DEMO=0` to start empty. Keep `META_LIVE_ENABLED=0` until publishing is explicitly configured. The dashboard environment selector does not enable publishing.
- The image includes graphical and headless Chromium. Interactive browser sign-in is available in Integrations. Local accounts, cookies, media and campaign records are not synced. Avoid importing a database with pending jobs or active connections.
- Use a Railway HTTPS domain targeting the configured port. Verify that `/api/v1/health` returns 200, unauthenticated `/api/v1/campaigns` returns 401, and authenticated `/api/v1/analytics/overview?environment=live` reports a recent worker heartbeat.

## Updates

Verify the target with `railway status`. Deploy from a clean source directory using `railway up --service relay --environment production --detach --json`. Check that exact deployment ID with `railway deployment list --service relay --environment production --json`, then repeat the HTTP checks. Back up the volume before schema changes.

## Meta business login

Set `RELAY_META_OAUTH=1`, `META_APP_ID`, `META_APP_SECRET`, `META_CONFIG_ID`, `META_GRAPH_VERSION`, `META_REDIRECT_URI` and an independent Fernet key in `META_TOKEN_KEY`. Register the exact callback URL in Meta's business login configuration. For this deployment the URL is
`https://relay-production-1004f3c6.up.railway.app/api/v1/integrations/instagram/callback`.
Open Integrations and choose Connect with Meta. Use the same browser throughout authorization. Grant the selected business accounts profile and content publishing permissions. Test each connection. Accounts without publishing permission remain in Review. Dashboard password and local browser launch routes are disabled in this mode. Browserless sign-in is available separately under Remote browser.

Publishing stays disabled until an operator explicitly enables `META_LIVE_ENABLED=1`. Inspect pending jobs before doing this. The Graph adapter supports approved non-AI JPEG feed posts only. It hands Meta a signed image link valid for 15 minutes. Reels and cross-account comments are unsupported in this mode. Do not requeue an uncertain result without checking Instagram.

## Operations and recovery

The authenticated endpoint `/api/v1/operations/status` returns the worker heartbeat, snapshot count, latest snapshot date and unresolved post count. See Integrations for the same indicators. The worker takes an integrity-checked SQLite snapshot daily in UTC under `/data/snapshots` on Railway. It keeps seven dates. Snapshots contain encrypted connection records. Keep the corresponding encryption key secure and separate. The snapshots do not include media or protect against volume loss.

The one-time local recovery archive at `data/cloud-recovery/history.zip` captures the imported live campaign history and media, excluding sessions and credentials. This is not a rolling backup. To reproduce it from a local source, run `python scripts/cloud_history.py export data NEW.zip` with a fresh filename. To restore, initialize a fresh, empty database with the same schema and demo seeding disabled, stop the workers, then run `META_LIVE_ENABLED=0 python scripts/cloud_history.py restore /path/to/data NEW.zip`. Confirm integrity and counts before restarting. The utility disconnects account records, blocks unsent jobs, removes pending comment approvals and pauses running campaigns.

## Optional local Chromium viewer

The following desktop, network diagnostics and SSH instructions apply only with `RELAY_BROWSER_BACKEND=chromium`. See Runtime browser below for the default Browserless setup.

Open Integrations → Remote browser. Choose Test controls for a temporary public HTTPS browser, or Open browser to manually sign into Instagram. Input and display stay inside the dashboard. Closing the dialog releases the session. Confirm the account appears in Integrations before relying on it. Meta login remains available. Instagram can rate-limit requests originating from Railway.

The Railway supervisor runs a fixed-command display launcher over a private Unix socket and a single threaded Gunicorn worker. Only a signed-in operator from the exact HTTPS origin configured in META_REDIRECT_URI may request a ticket. The ticket expires in 30 seconds, is consumed once, and is tied to the operator's session cookie. The embedded viewer exchanges RFB frames over WSS. It uses the existing HTTPS domain and no extra public ports. The VNC password is transient. Do not log WebSocket frames or share a workspace session. Keep the service at one process and one replica, since ticket state lives in process memory.

The display runs under a separate desktop UID with a temporary profile. An isolated preview discards its changes. A successful sign-in promotes the confirmed profile to the private data volume. The optional SSH utility below remains available to administrators for diagnostics.

## Browser diagnostics

In Test controls, enter a public DNS hostname or HTTPS URL. Back, forward and reload control the temporary Chromium page. The diagnostics drawer reports the main document status chain, DNS outcome, negotiated HTTPS protocol when available, observed restrictions and Retry-After. An HTTP status identifies a response from the website. A Relay block means the preview refused the destination. A successful response does not imply every feature worked.

Only the embedded preview uses the public HTTPS gateway. It accepts port 443 and public DNS names, resolves IPv4 addresses on Railway and connects to a checked address. Loopback, IP literals, private results and mixed public/private answers are denied. Downloads, service workers, additional windows and site WebSockets are disabled. Use public pages only. Do not enter credentials or sensitive URLs. The preview does not save profiles. Session limits are 15 minutes overall and 5 idle minutes.

The Instagram flow and action agent retain separate restrictions. Do not use the preview to repeat a rate-limited login. The optional SSH diagnostic preview below remains offline.

## Optional SSH desktop (Chromium only)

From the Relay checkout on a trusted PC with Python 3, OpenSSH, a graphical browser, and a registered Railway SSH key, run:

```sh
python3 scripts/relay_desktop.py
```

A local tab opens a one-time noVNC session on loopback through SSH. Keep the terminal running. Enter credentials and any verification codes directly into Instagram in the remote window. Do not save passwords in Chromium or share the viewer URL. Wait for the terminal to confirm the account before closing the tab. The viewer can display a disconnected message after successful sign-in. Check Integrations for the saved account. Close the tab to abandon an unfinished login. A session expires after 5 idle minutes or 15 minutes total. One operator can sign in at a time.

The private browser uses an isolated Linux user. Relay stores the confirmed Chromium profile under /data/browser_profiles and associates it with the account on this deployment. Treat profiles as sensitive session data. The cloud service and administrators with SSH access are trusted. NoVNC's local WebSocket may appear unencrypted because SSH provides transport encryption between machines. Do not expose ports 5901 or 6080 through Railway networking. The browser desktop is intended for sign-in, not a shared general-purpose desktop.

The local script targets this production service instance. If the service is recreated, confirm the new destination with `railway ssh config --service relay --environment production --dry-run` before updating TARGET. Test the display, keyboard and mouse without connecting an account via `.venv/bin/python scripts/relay_desktop.py --check` on a workstation with Playwright Chromium installed. Keep Meta OAuth available for business accounts. The desktop does not enable live publishing or provision AI provider credentials.

For an interactive four-minute preview with no automatic navigation or saved profile, use `python3 scripts/relay_desktop.py --preview`. If Instagram returns HTTP 429, pause sign-in attempts. A working desktop does not guarantee provider access. Use Connect with Meta for supported professional accounts. No automated login retry is scheduled.

## Runtime browser

Relay defaults to Browserless Cloud. Set `BROWSERLESS_TOKEN` and a stable Fernet `META_TOKEN_KEY` in the server environment or local `.env`. Remove any previous backend override or set `RELAY_BROWSER_BACKEND=browserless`. Restart the server and worker. Keep both keys private.

Open Integrations → Remote browser → Test controls to check typing and clicks. Close it, then choose Open browser and complete Instagram sign-in and 2FA. Wait for confirmation and use Test connection to verify a fresh browser can reuse the login. Existing local profiles need a new sign-in.

Browserless hosts the browser and handles login input. Relay saves only encrypted Instagram cookies under the account profile and restores them in a fresh browser for later jobs. Treat live viewer links as credentials. One interactive viewer runs at a time. The free-tier configuration allows 90 seconds for interaction and 120 seconds per browser, including navigation and verification. Longer AI jobs may time out. Check Instagram before retrying any uncertain publish.

For local Chromium only, set `RELAY_BROWSER_BACKEND=chromium` and install Chromium with `python -m playwright install chromium` outside Docker. The console E2E suite uses its own Playwright browsers.
