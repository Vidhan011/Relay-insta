# Instagram integration (instagrapi)

RELAY posts, comments and polls through [instagrapi](https://github.com/subzeroid/instagrapi),
an unofficial client for Instagram's private mobile API. There is no OAuth app, no Meta
developer registration, no public HTTPS media origin and no signed-JPEG route. RELAY
uploads media from its own filesystem, so nothing needs to be publicly reachable.

> Instagram's private API is operated against the Instagram Terms of Service and can
> rate-limit, challenge or block accounts. Keep the number of connected accounts and the
> automation volume low, keep using one saved device per account (RELAY persists the
> instagrapi session encrypted per connection), and expect to re-authenticate when
> Instagram shows a challenge.

## Setup

1. In the server `.env`, set `META_TOKEN_KEY` to a Fernet key
   (`.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
   It encrypts Instagram passwords and instagrapi session blobs at rest. RELAY refuses to
   connect live accounts without it, and live publishing also requires
   `META_LIVE_ENABLED=1` and the workspace password settings below.
2. Restart RELAY. In **Integrations → Instagram**, enter the account's Instagram username
   and password. If Instagram asks for a two-factor code, enter it in the verification
   code field; the same field is where a later 2FA prompt is resolved.
3. Keep **Test connection** green afterwards — it re-logs the session and reports whether
   Instagram accepted it. A cached session is reused; if Instagram rotates it, the refreshed
   settings are Fernet-encrypted and written back automatically.

## Browser sign-in (recommended)

Use this when the username and password login fails. That happens often, because Instagram distrusts new private-API devices.

1. Under **Integrations → Instagram**, click **Sign in with browser**. A Chromium window opens on the computer running RELAY.
2. Sign in there yourself, including any two-factor code, "was this you?" check or other security step.
3. RELAY waits until Instagram sets its session cookie. It then reads the account's profile to confirm which account it is, and lists the account as **Browser sign-in**.

RELAY never sees the password. The signed-in Chromium profile is kept in `data/browser_profiles/<instagram user id>/` (mode 0700). Anyone with access to that folder can act as the account. To disconnect, delete the folder.

How actions run for browser accounts (`relay/igbrowser/`):

- **Reads** (recent posts, comments, comment-by-link lookup) open the real profile or post page and pick up the JSON the page loads for itself, mostly GraphQL responses. The old `/api/v1` web endpoints now return 404, and GraphQL query ids change often, so RELAY calls neither directly. Only posts owned by the account are kept; the profile page also loads ads and suggested posts. A read takes about 8–13 seconds. Comments are the ones a post page loads at first (about 15) plus the replies RELAY can expand.
- **Writes** (comment, reply, publish a photo) are done by Claude through computer use on that page. Claude needs `ANTHROPIC_API_KEY`. RELAY enforces these limits whatever Claude asks for:
  - It can type only the approved comment, caption or alt text.
  - It can press only a short list of keys, with no clipboard and no browser shortcuts.
  - The file picker only ever receives the approved image.
  - The page must stay on instagram.com.
  - A login, challenge or suspension page stops the run immediately. Claude never signs in or answers security checks.
  - Each run has a step limit and a time limit.
- **Verification:** after Claude finishes, RELAY reads the post or the profile back to find the new comment or post. If RELAY can't find it, the item is marked uncertain and is never retried automatically.
- **Window visibility:** windows are shown by default so you can watch. Set `RELAY_BROWSER_HEADLESS=1` to hide them, though Instagram may treat headless browsers with more suspicion.
- **One account at a time:** each account's profile is locked while it is in use, so actions on one account run one after another.

If Instagram signs the account out or asks for a check, actions fail with a "sign in again" message. Click **Sign in with browser** again; it replaces the saved profile.

## Browserless cloud browser

Instead of running a local Chromium profile, RELAY can drive a managed cloud browser on
[Browserless](https://browserless.io) that reuses the same signed-in Instagram state. This keeps the
browser off the machine running RELAY and lets many accounts share one cloud fleet.

1. Sign each account in locally first (the **Sign in with browser** flow above), so a signed-in profile
   exists under `data/browser_profiles/<instagram user id>/`.
2. Import each profile into Browserless with the CLI, naming the cloud profile after the account's
   Instagram handle (RELAY looks the profile up by handle):

   ```sh
   npm install -g @browserless.io/cli
   printf '%s\n' "$BROWSERLESS_TOKEN" | browserless auth login
   browserless profile sources add --name ig-<user id> --path /usr/bin/google-chrome \
     --user-data-dir data/browser_profiles/<user id>
   browserless profile upload --browser ig-<user id> --profile Default \
     --name <handle> --only-domain instagram.com --accept-terms
   ```

3. In the server `.env`, set `RELAY_BROWSER_BACKEND=browserless`, `BROWSERLESS_TOKEN` and (optionally)
   `BROWSERLESS_ENDPOINT` (defaults to `wss://production-sfo.browserless.io`). Restart RELAY.

Reads and writes then run in the cloud browser with the imported profile. The local profile directory
remains the account's lock and record, and **sign-in is still local**: the visible sign-in window always
opens on the machine running RELAY, so re-import the profile after re-signing an account. Publishing a
photo or reel uploads the media file through the browser, so verify that path against your Browserless
plan before relying on it in production.

Browserless sessions have a per-plan maximum length (2 minutes on the current plan). RELAY sets the
session timeout from `BROWSERLESS_TIMEOUT_MS` (default 120000). The Claude computer-use agent can take
longer than that for a publish, so a longer-session plan is required for reliable Claude-driven writes;
deterministic reads and short writes fit within the default.

## Upgrading from the old Meta login

Accounts connected with the removed Meta OAuth login hold an OAuth token, not a password.
RELAY never sends that token to Instagram (a wrong-password login can lock the account).
Integrations shows those accounts as needing a reconnect: enter the username and password
once, plus the 2FA code if Instagram asks for one.

## What is supported

- Posting a single approved JPEG feed image with caption, alt text and AI-generated labels.
- Listing recent posts and their comment threads; drafting replies with Claude
  (auto-reply per post with a daily cap; flagged comments always wait for a person).
- Commenting on any public post by URL (`Engagement → Comment on a post by link`).
  Comments are written by the connected account, not by the post's owner.
- Only image/JPEG publishing is supported; carousels and stories are out of scope.

## What is not supported

- OAuth / official Graph API login (the previous integration was removed).
- Public media hosting: the signed-JPEG route, the media tunnel and S3 media storage are
  gone. Do not set the removed `META_*` variables.
- Token renewal: instagrapi sessions are refreshed automatically on each action. The old
  **Refresh token** button is gone; **Test connection** is the equivalent check.
- Insights reads against the Graph API. Follower counts are read from the profile on
  demand (`Sync profile`).

## Accounts and safety

- Passwords and session state are Fernet-encrypted (`META_TOKEN_KEY`) in the SQLite data
  directory; they are never returned by the API or logged.
- `META_LIVE_ENABLED=0` (the default) blocks all live sends. Emergency stop and the worker
  pause block them as well. Quarantined "Unknown outcome" jobs are quarantined for a
  reason: the outcome could not be verified over the API. Check the account in RELAY
  before retrying.
- Disconnect removes the local credential only; it does not revoke anything on Instagram's
  side.
- A parked challenge (SMS/email/selfie) must be completed in the Instagram app itself;
  RELAY cannot resolve it.

## Simulated accounts

Simulation accounts behave as before — the same drafting, approval and send flows run with
`META_LIVE_ENABLED` irrelevant, because nothing leaves the server.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `challenge_required` / 2FA requested | Complete the challenge in the Instagram app, then **Integrations → Test connection**. |
| `feedback_required` / rate limited | Stop automated actions for this account for a while; Instagram intermittently blocks automation bursts. |
| Account "not connected" / session rejected | Disconnect and reconnect with the current password; consider whether the account is flagged for checkpoint. |
| "Could not verify the published post" | The post may be visible anyway — open the account in RELAY before re-queueing the job. |
