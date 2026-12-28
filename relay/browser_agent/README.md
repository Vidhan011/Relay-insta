# Relay Browser Agent (supervised, single account)

A human logs in once to one account in a Browserless session; the agent
only acts after re-verifying the visible handle, under a daily cap, after you
type a per-action confirmation. Challenges abort the run. There is no fleet
mode, no evasion, no unattended action.

## Setup

    python -m pip install -r requirements.txt

Set `BROWSERLESS_TOKEN` and `META_TOKEN_KEY` in the server environment. Sign in through Integrations and set `profile_dir` in the agent state to that account’s `data/browser_profiles/<instagram-user-id>` directory.

Set your handle (yours only), without @:

    mkdir -p data/browser_agent
    printf '{"handle": "yourhandle", "daily_cap": 5, "allowed_actions": ["comment"]}\n' > data/browser_agent/state.json

## Run

Dry run (default; no live call, nothing posted):

    python -m relay.browser_agent.runner --action comment --url https://www.instagram.com/p/XXXX/ --text "hello" --confirm "POST yourhandle"

Live (you type the confirmation; the window is headed so you watch):

    RELAY_BROWSER_AGENT_LIVE=1 python -m relay.browser_agent.runner --action comment --url https://www.instagram.com/p/XXXX/ --text "hello" --confirm "POST yourhandle"

Kill switch:

    touch data/browser_agent/KILL

Audit log: `data/browser_agent/audit.jsonl`.

## Hard stops

- `KILL` file present → all actions blocked.
- `state.json` handle empty or mismatched with the visible profile → blocked / `reauth_required`.
- Challenge page (2FA, checkpoint, “confirm it’s you”) → abort; resolve manually in the app.
- Daily cap reached → blocked until tomorrow (UTC).
