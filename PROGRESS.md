> Historical development notes. For the current setup, see [Accounts](docs/instagram.md).

# Progress: Relay × Insta-orchestrator fusion

_Last updated: 2026-12-05_

## State
- Repo: `/home/psvenom/Relay-insta`, branch `feat/claude-studio` — **all work uncommitted**.
- Phase 1 built: Claude adapter (`relay/studio/claude.py`, replaces OpenAI advice), Content Studio
  (`relay/studio/content.py`, `routes.py`, `web/src/studio.jsx`), migration `relay/migrations/005.sql`,
  AI label + alt text in `relay/meta.py`, pasted-token connect + auto refresh (`relay/studio/tokens.py`),
  studio worker thread (`relay/worker.py`). Docs updated (README, docs/instagram.md, docs/architecture.md).
- Tests: `.venv/bin/python -m unittest discover -s tests` → 30 pass (21 original + 9 in `tests/test_studio.py`).
- Frontend built into `web/dist` (`npm --prefix web run build`).
- `.env`: cleaned (backup `.env.bak`), Anthropic key verified, `META_LIVE_ENABLED=0`.
- Running: `./scripts/quick-tunnels.sh` in Terminal tab "relay tunnels" — console + OAuth callback tunnel,
  media gateway tunnel, Relay on :8765. Public checks passed. Addresses change each start.
- cloudflared 2026.12.0 in `~/.local/bin` (checksum verified). No domain → named tunnel not possible yet.

- Browser-verified (throwaway copy, Claude off, seeded draft): Content Studio → draft inspector → creative →
  approve → editorial campaign → plan → approve → simulated publish = Verified/Completed. Integrations renders.
  Fixed during check: squashed checkboxes in the drawer, arc-label overlap, drafts-table text overflow.

- Permanent callback via Tailscale Funnel: `scripts/quick-tunnels.sh` now accepts `RELAY_PUBLIC_ORIGIN`
  (skips the console quick tunnel). Waiting on the user to install Tailscale + sign in + `tailscale funnel --bg 8765`;
  then set `RELAY_PUBLIC_ORIGIN=https://<machine>.<tailnet>.ts.net` in .env, restart the script, update Meta app once.

## In progress: Engagement (comments + reply automation), started 2026-12-05
- Live accounts connected via Unified Login: syntx.dev, thatldragoguy — scopes lack `instagram_manage_comments`
  → user must add it to Meta login configuration 1884062352587411 and reconnect.
- Plan: migration 006 (engagement_posts, engagement_items); `relay/studio/engagement.py` (sync posts, poll watched
  posts, Claude reply drafts with flags, auto-send rules w/ daily cap, send via worker studio thread, respects
  emergency stop / worker pause / META_LIVE_ENABLED); meta.py comment functions + business_discovery lookup for
  "comment on a post by link" (manual text only, never automated; Meta may reject non-owned media);
  allow manage_comments scopes in OAuth; routes; `web/src/engagement.jsx` + nav; tests `tests/test_engagement.py`.
- Simulation: "Simulate a comment" on verified sim posts to test the reply flow without Meta.
- DONE (code): migration 006, engagement.py, meta comment calls, routes, engagement.jsx + nav, tests (36 pass).
  Fixed: comment-by-link now checks confirmation before calling Meta.
- Browser-verified on throwaway copy with real Claude: simulated "Beautiful" → Claude reply draft → approve → Sent.
- BLOCKED on user for the live test: add instagram_manage_comments to Meta config 1884062352587411 + reconnect
  thatldragoguy; set META_LIVE_ENABLED=1. Whether Meta permits comments on non-owned media (wbba.official) is unconfirmed.
- Main Relay restarted with engagement code (schema 6), META_LIVE_ENABLED=1. Callback now
  https://emma-administration-hudson-jam.trycloudflare.com/api/v1/integrations/instagram/callback — user must register it
  in Meta and reconnect thatldragoguy, then Engagement → Comment on a post by link.
- Both accounts reconnected 13:56 UTC with instagram_manage_comments.
- Live test (wbba.official post): Business Discovery lookup refused by Meta — "(#10) Application does not have
  permission for this action". Nothing queued/posted.
- LIVE SUCCESS 2026-12-05 14:00 UTC: "Beautiful" posted by thatldragoguy on its own post instagram.com/p/DgeeebVkQFF
  via Engagement worker; Meta comment id 18134001155493184, confirmed by reading comments back.
- Cross-account test: thatldragoguy → syntx.dev post DQ6iBFLDaG_ "Beautiful" was accepted (id 17969598969209214) but
  Instagram attributed it to @syntx.dev (Unified Login shares one business token; API comments post as the media owner).
  Relay now refuses comment-by-link on another connected account's post (code + test, 37 pass). Running server still
  has old code until restart (restart changes the quick-tunnel callback). Misattributed comment still live. (new code + migration) — restarting quick-tunnels.sh
  changes the callback URL unless RELAY_PUBLIC_ORIGIN (Tailscale) is set.

## E2E harness (2026-12-07)
- `e2e/`: Playwright console suite, one isolated hermetic RELAY server per parallel agent; local + BrowserStack (Local tunnel) matrix in `e2e/platforms.yaml`. 8 scenarios, 16/16 pass on local Chromium desktop + mobile (twice). BrowserStack path not yet run (no credentials). Harness unit tests in `tests/test_e2e_harness.py` (suite now 42).
- Fixed: Execution Monitor simulation controls overflowed at phone width (`.execution-notice .push` wrap, ≤760px).

## Instagram via instagrapi (2026-12-07)
- Fixed: legacy Meta-OAuth connections (`login_method='unified'`) were decrypted and sent to Instagram as passwords → now refused before any login, flagged by migration 008, shown as "reconnect" in Integrations/Engagement.
- Fixed: 2FA code from the connect form was dropped in `tokens.connect_password`.
- syntx.dev and thatldragoguy must be reconnected with username + password (user does this in the UI). Anthropic key verified 2026-12-07. Tests: 45 pass.

## Browser sign-in + Claude computer use (2026-12-07)
- The instagrapi password login kept failing, so `relay/igbrowser/` was added.
  - Manual sign-in in a RELAY-launched Chromium profile, per account (`signin.py`, run as a subprocess and polled by the UI).
  - In-page web API reads (`profile.py`, `ops.py`).
  - Claude `computer_toolset_20260801` writes with hard guards, verified by reading back (`agent.py`).
- `meta.py` dispatches connections with `login_method='browser'` to `igbrowser.ops`. Password connections are unchanged.
- Tests: `tests/test_igbrowser.py`. The agent loop was smoke-run on a local fake post: it posted the approved text once and ignored an injected instruction.
- Sign-in and reads were verified live on @thatldragoguy on 2026-12-07: profile, own posts, comments and lookup by URL.
  - Reads harvest the page's own GraphQL JSON, because the `/api/v1` web endpoints return 404.
- A live comment through Claude worked on 2026-12-07: 7 actions, 32s, verified by reading the post back. A live publish (76s, 20 actions, image via file chooser) and a cross-account comment (36s) worked on 2026-12-09. Reply has not yet been run live.

## Open items
- User must paste the current OAuth callback URL into the Meta app after each tunnel start.
- Phase 2 (not started): carousel publishing, Engagement inbox (comment replies), Claude campaign assistant.
- Original orchestrator repo `/home/psvenom/Insta-orchestrator` also has uncommitted harness work.

## Gotchas
- Don't set `META_MEDIA_TUNNEL_URL_FILE` to a missing path: Relay then ignores `META_PUBLIC_MEDIA_BASE`.
- `RELAY_SECURE_COOKIE=1` → sign in via the HTTPS tunnel URL.
- Pasted-token publish permission is detected by reading `content_publishing_limit` (unconfirmed in Meta docs).
