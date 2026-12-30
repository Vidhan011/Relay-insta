# Instagram accounts on Browserless

## Setup

1. In Browserless, save one authenticated profile per Instagram account you manage. Complete login and security checks there. Profile names can differ from Instagram handles.
2. In the Relay checkout, set a private `.env` with `BROWSERLESS_TOKEN`, `RELAY_ACCESS_PASSWORD`, `RELAY_SESSION_KEY` (at least 32 characters), `RELAY_SECURE_COOKIE=1` and `META_TOKEN_KEY`. Keep the existing Fernet key on upgrades. On a new install generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Set `ANTHROPIC_API_KEY` for writing and drafting. Leave `META_LIVE_ENABLED=0` during setup.
3. Start the server and worker with `python -m relay.dev`. Sign in to Relay. Choose **Live** in the workspace selector, then **Accounts → Sync profiles**. Sync lists cloud metadata. It also moves missing or renamed connections to Review.
4. Choose **Verify** beside a profile. Relay opens the named browser, checks Instagram's account ID against the profile page, and stores the mapping. **Verify all** repeats this in sequence. Keep the page open and allow for Browserless usage charges. A cookie count cannot confirm login.
5. Check **Engagement → Load recent posts**. Open the account in **Accounts** to save its Content Studio voice. Choose **Campaigns → New campaign** to start an editorial storyboard. Use **Sponsored or advanced** for commercial terms and budgets.
6. Before enabling writes, check **Settings** and **Schedule** for old jobs and review any watched posts with automatic replies. To publish, set `META_LIVE_ENABLED=1`, restart both services and explicitly approve and start the campaign with `PUBLISH LIVE`. Browser actions send signed-in screenshots to Claude. Review the service terms, permissions and privacy implications before use.

## Recovery

Refresh expired logins or complete challenges in Browserless, then sync and verify again. Relay rejects a profile that changes Instagram identity. Disconnecting removes the local mapping and leaves the cloud login intact. If replacing a profile for the same Instagram ID, disconnect the old mapping first. Browserless session limits can interrupt long uploads. Check Instagram before retrying any uncertain action.

## Upgrading

Back up the SQLite database and media before upgrading. Migration 012 marks previously Ready live accounts for review. Verify accounts to replace their old connection records. The migration preserves history and does not delete old profile files, backups or legacy credentials on disk. The new runtime never uses those logins. Keep previous data protected. For rollback, restore the pre-upgrade backup with the earlier code.

Browserless stores signed-in state. Relay keeps profile IDs, names, account metadata and encrypted identity references. Local files in `data/account_locks` only coordinate processes. **Settings** shows whether the token is configured. Sync tests API access. To list saved profiles from the terminal use `python -m relay.browserless`.
