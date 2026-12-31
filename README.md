# RELAY

RELAY is a local workspace for planning, approving and scheduling Instagram campaigns. Build a storyboard of posts and comments, review creative assets, and track delivery from the timeline. A Python worker runs scheduled jobs while the React console shows their progress.

**Using an existing Browserless token?** Open **Live → Accounts → Sync profiles**. Check that you recognise the saved profiles, then select **Verify** beside one. This opens a cloud browser and checks the Instagram account ID and handle. Only verified accounts can publish. **Verify all** checks each saved profile sequentially and consumes browser time. Relay automatically fits tall and ultrawide still images onto a feed canvas using the dominant border colour. Transparent edges default to white. Review the fitted JPEG before approval. The original stays under **Versions**. For an existing image, open **Media Library → Fit image to canvas → Auto-fit for Instagram → Create preview version**. Approve and select that version in the campaign.

See the [account guide](docs/instagram.md).

With no token, fresh installs open the Sandbox with fictional accounts and campaigns. Brands and media are shared across workspace views. Use a separate data directory for fully isolated tests.

## Start the app

### Local quick start

With Python 3.12 or later, run these commands from the repository root. The repository includes the built web console.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m relay.dev
```

Open [RELAY on localhost](http://127.0.0.1:8765). The command starts both the web server and the worker. Press Ctrl+C to stop them.

On macOS, you can also open `Start-Relay.command` or run `bash Start-Relay.command` to install dependencies and open the console automatically.

### Docker

With Docker Compose 2.24 or later, start both services from the repository root.

```sh
docker compose up --build
```

Docker exposes the [same local URL](http://127.0.0.1:8765) and shares a named volume between the API and worker. Run `docker compose stop` to stop both services and preserve their data.

### Workspace data

The server applies database migrations and seeds the demo automatically. SQLite and media files live in `data/` locally or the `relay_data` volume in Docker. Set `RELAY_DATA` to change the local directory. Stop the app before backing it up. The default demo opens as the local operator, so keep it on loopback.

## Try the campaign workspace

1. Choose **Sandbox** and open **Campaigns**. Open **Carrera India Launch** to explore an existing storyboard. Use **Find a post** to select a handle or filter for posts that need attention.
2. In **Timeline**, switch between upcoming work and history. Click an entry to inspect it or use the graph button on its right to locate the corresponding post or comment. Times are shown in IST.
3. Return to **Campaigns** and choose **New campaign** to make an editorial workspace. Enter the brand and brief. For a commercial campaign, choose **Sponsored or advanced** to set the audience, accounts, creative pool and budget.
4. In **Agents**, save instructions for each writer. Local templates work offline in simulation. On the **Storyboard**, choose **Run writers** to preview a proposed caption and optionally pass it to the comment writer. You can also choose **Add post** to write by hand.
5. Choose a Ready account, media with the appropriate usage rights and a future time. Review the creative. Open a comment to approve it separately and choose its time. Changing a parent post resets its comment approvals.
6. Select **Generate plan**. Use **Details → Strategy** to check any blockers and **Details → Distribution** to review assignments. Request approval, approve the campaign and schedule the posts.
7. Choose **Run now** on a scheduled simulation post to make that branch due. The worker waits for a verified post before sending its approved comment. Inspect delivery in **Details → Execution** and results in **Details → Performance**.

Stars, the grid or list preference and manually arranged graph positions are saved in this browser. Relay stores campaign records, instructions, approvals and delivery history on the server. Use Ctrl+K or ⌘K to find campaigns, accounts, assets and tools.

For a 250-job run, restore fictional authorisations in **Settings**, select all eligible accounts in the builder and allocate a sufficient budget. A budget of ₹80,00,000 covers the seeded creator fees before any production allocation. Jobs are intentionally staggered. **Advance schedule** makes the pending simulated jobs due immediately. The **Settings** screen can pause the worker, stop publishing across both environments or reset simulation campaigns and their execution history. Reset preserves brands, uploaded assets and live campaigns.

## Optional integrations

Use [`.env.example`](.env.example) as a template for a private `.env` file. Restart RELAY after changing settings. Keep credentials, browser profiles and campaign data out of Git.

### Content Studio and engagement

Set `OP_API_KEY` to your OpenRouter key. Relay sends drafts and planning prompts through OpenRouter to Claude Sonnet 5.6, and browser action screenshots to Claude Haiku 5.5. Use `RELAY_CLAUDE_MODEL` and `RELAY_BROWSER_MODEL` to override them. Open **Content Studio** to draft a series of posts for an account you own. Each voice profile defines the persona, audience, hashtag groups and brand keywords.

1. Open a verified account in Accounts. Enter its topic, audience and writing style and choose **Save voice**. Content Studio also accepts bulk voice imports from `accounts.yaml`. Use **Publishes as** to select a simulation account for a dry run.
2. Select **Draft next post**. The worker asks Claude to plan the series and draft the next post. Open the draft when it appears in the table.
3. Open a draft to edit the caption, hashtags and alt text, redraft with a note, or reject it. Copy the image brief, produce the image, upload the JPEG, PNG or WebP and confirm you own it. This creates an owned, unpaid-editorial **creative** with the caption, hashtags and disclosure line combined, and Instagram's AI label on by default.
4. Approve the creative and select **Create editorial campaign**. Confirm that the content is unpaid and the account is yours. Generate the plan, review it and approve it before scheduling.

In **Engagement**, review comment threads, draft replies or comment on a post by link. You can enable automatic replies per post with a daily cap. Flagged comments wait for human review.

### Live Instagram publishing

Relay automatically fits tall and ultrawide still images onto a feed canvas using the dominant border colour. Transparent edges default to white. Review the fitted JPEG before approval. The original stays under **Versions**. For an existing image, open **Media Library → Fit image to canvas → Auto-fit for Instagram → Create preview version**. Approve and select that version in the campaign.

See the [account guide](docs/instagram.md). Set the workspace credentials, `META_TOKEN_KEY` and `BROWSERLESS_TOKEN` in your private environment. Browserless stores logins. Relay checks identity at verification and the Instagram user ID at each browser launch. Browser writes use Claude and send screenshots of the signed-in page to the provider. Live campaigns support JPEG photos and MP4 reels. The Content Studio draft attachment is JPEG only.

Enable `META_LIVE_ENABLED=1` only when ready for live sends. Starting a live campaign requires approval and the confirmation text `PUBLISH LIVE`. **Settings → Publishing control → Stop publishing** blocks new dispatches. Requests already sent to Instagram may still complete. Check the account before retrying a job marked **Unknown outcome**.

## Observe a live campaign locally

Run [the campaign observer](scripts/observe_campaign.py) in a second terminal with the virtual environment active. Replace `RLY-123` with an existing **live** campaign ID. The script reads the default local database at `data/relay.sqlite` in read-only mode. It does not use `RELAY_DATA`, contact Instagram or dispatch jobs.

```sh
python scripts/observe_campaign.py RLY-123
```

The observer takes a snapshot immediately and then hourly for 24 hours. It writes UTC timestamps, campaign state, account roles and connection status, job attempts, comment approvals and live metrics to `data/observations/RLY-123/observations.csv`. Keep the CSV private because it includes account handles. Press Ctrl+C to stop early. Restarting with the same file resumes the original observation window.

## Development and tests

Use Node.js 20.19 or later to rebuild the console after frontend changes. Run the following from the repository root with the Python environment active.

```sh
PYTHON_DOTENV_DISABLED=1 python -m unittest discover -s tests -v
npm --prefix web ci
npm --prefix web run build
```

Browser tests run against isolated simulation workspaces. See the [end-to-end testing guide](e2e/README.md) for local and BrowserStack setup.

The OpenAPI operation catalog is served at [OpenAPI JSON](http://127.0.0.1:8765/api/v1/openapi.json). Dates entered without a timezone use Asia/Kolkata. Monetary API inputs use integer minor units. Cookie-authenticated writes require the `X-Relay-Action: 1` header.

See [Architecture and delivery notes](docs/architecture.md) for verified behavior, limitations and the production checklist.
