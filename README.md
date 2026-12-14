# RELAY

RELAY is a local campaign operations console for planning, reviewing, scheduling and simulating sponsored creator campaigns. The demo starts with 250 fictional accounts, five sample campaigns and their stored publishing history.

## Start the app

**macOS:** Open `Start-Relay.command`, or run `bash Start-Relay.command` from Terminal. It creates a Python environment, installs dependencies on first launch and opens the console. The packaged frontend is already built.

**Docker:** With Docker Compose 2.24 or later, run:

```sh
docker compose up --build
```

Open [RELAY on localhost](http://127.0.0.1:8765). Docker starts an API service and an independent worker with a shared named volume. The default host binding is loopback.

**From source:** Use Python 3.12+ and Node 20.19+.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
python -m relay.dev
```

The server applies the SQL migration and seeds the demo automatically. It stores the database and media in `data/` for local runs and `relay_data` in Docker. Use `RELAY_DATA` to select a persistent local data directory. Back up the data directory while the app is stopped. The first account and sample IDs stay stable across startup. In the demo, the workspace opens as the local operator. Set a private password and stable session key in `.env` for authenticated access.

## Try the campaign workspace

1. Leave the workspace in **Simulation** and open **Campaigns**. Open **Carrera India Launch** to explore an existing storyboard. Use **Find a post** to select a handle or filter for posts that need attention.
2. In **Timeline**, switch between upcoming work and history. Click an entry to inspect it or use the graph button on its right to locate the corresponding post or comment. Times are shown in IST.
3. Return to **Campaigns** and choose **New campaign** to make an editorial workspace. Enter the brand and brief. For a commercial campaign, choose **Sponsored or advanced** to set the audience, accounts, creative pool and budget.
4. In **Agents**, save instructions for each writer. Local templates work offline in simulation. On the **Storyboard**, choose **Run writers** to preview a proposed caption and optionally pass it to the comment writer. You can also choose **Add post** to write by hand.
5. Choose a Ready account, media with the appropriate usage rights and a future time. Review the creative. Open a comment to approve it separately and choose its time. Changing a parent post resets its comment approvals.
6. Select **Generate plan**. Use **Details → Strategy** to check any blockers and **Details → Distribution** to review assignments. Request approval, approve the campaign and schedule the posts.
7. Choose **Run now** on a scheduled simulation post to make that branch due. The worker waits for a verified post before sending its approved comment. Inspect delivery in **Details → Execution** and results in **Details → Performance**.

Stars, the grid or list preference and manually arranged graph positions are saved in this browser. Relay stores campaign records, instructions, approvals and delivery history on the server. Use Ctrl+K or ⌘K to find campaigns, accounts, assets and tools.

For a 250-job run, restore fictional authorisations in **Settings**, select all eligible accounts in the builder and allocate a sufficient budget. A budget of ₹80,00,000 covers the seeded creator fees before any production allocation. Jobs are intentionally staggered. **Advance schedule** makes the pending simulated jobs due immediately. The **Settings** screen can pause the worker, stop publishing across both environments or reset simulation campaigns and their execution history. Reset preserves brands, uploaded assets and live campaigns.

## Configuration and tests

Copy `.env.example` to `.env` for optional providers. Set `ANTHROPIC_API_KEY` to enable Claude (model `claude-opus-5-5` by default, override with `RELAY_CLAUDE_MODEL`). Claude drafts content in **Content Studio** and adds advisory text to saved plans; it receives the campaign brief, objective, proposed creator count and blockers. It has no publishing tools. Deterministic services retain approval authority and write the plan.

## Content Studio (Claude drafting for owned accounts)

Content Studio brings the Insta-orchestrator's drafting into RELAY. Each owned account gets a **voice profile** (persona, audience, hashtag groups, brand keywords). Claude plans a **narrative arc** for the account and drafts one post per story beat. A draft is never published directly:

1. **Import** an Insta-orchestrator `accounts.yaml` in Content Studio (or run `python -m relay.studio.content accounts.yaml`). Profiles link to connected live accounts by handle; link others with the **Publishes as** selector (a simulation account works for a dry run).
2. Select **Draft next post**. The worker asks Claude for the next beat (and a new arc when one finishes). Drafts appear in the table within a minute.
3. Open a draft to edit the caption, hashtags and alt text, redraft with a note, or reject it. Copy the image brief, produce the image, upload the JPEG and confirm you own it. This creates an owned, unpaid-editorial **creative** with the caption, hashtags and disclosure line combined, and Instagram's AI label on by default.
4. Approve the creative, then **Create editorial campaign** (you attest it is unpaid content on an account you own). Generate the plan, approve it, and start it as usual; live campaigns still require `PUBLISH LIVE`.

Content Studio generates single-image posts today, matching what the publisher supports. Carousel publishing and the comment-reply inbox are the next phase.

For Instagram, review [Instagram setup](docs/instagram.md). Accounts connect under **Integrations** with their Instagram username and password; RELAY verifies the login with instagrapi, encrypts the password and the session state at rest, and reuses the session on each action. The integration supports posting an approved JPEG feed image and commenting/reply automation; there is no OAuth flow and no public media hosting requirement. Live publishing requires secure workspace configuration, rights, and deliberate live confirmation. Instagram's private API is used against the Instagram Terms of Service; keep automation volume low.

Stop publishing in **Settings → Publishing control → Stop publishing**. This stops new jobs from being dispatched. A request already sent to Instagram may complete. To stop the local worker and web server press Ctrl+C in their Terminal window. For Docker, use `docker compose stop`. Both preserve stored records.

```sh
python -m unittest discover -s tests -v
npm --prefix web run build
```

Browser end-to-end tests run against isolated, simulation-only RELAY instances, locally or in parallel on BrowserStack: see [e2e/README.md](e2e/README.md) (`python -m e2e.run`).

The OpenAPI operation catalog is served at [OpenAPI JSON](http://127.0.0.1:8765/api/v1/openapi.json). Dates entered without a timezone use Asia/Kolkata. Monetary API inputs use integer minor units. Cookie-authenticated writes require the `X-Relay-Action: 1` header.

See [Architecture and delivery notes](docs/architecture.md) for verified behavior, limitations and the production checklist.
