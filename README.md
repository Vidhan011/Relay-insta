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

## Run a demonstration

1. Open **Distribution Network** to browse the 250 fictional accounts. Switch to **Topology** to expand geographic or category groups and inspect actual campaign relationships.
2. Add a brand in **Brands**. Select **New campaign**, enter the brief, choose a market and select a handful of Ready accounts.
3. Upload a JPEG in **Creative assets**. Add a sponsorship disclosure, review the preview and approve the creative. Set the campaign budget and schedule.
4. Generate the plan. Review the specialist decisions, exclusions, committed budget and asset assignments. Open the campaign, request approval and approve it.
5. In **Execution Monitor**, select **Inject transient failure**. Return to the approved campaign and select **Start simulation**. The worker retries the failed publication and verifies the simulated records. Use **Event log** and either job's inspector to examine the attempt history.
6. Open **Performance** for recorded metrics. Export CSV or open the printable report, which also has a Print / Save PDF button.
7. Stop and restart the app. Campaigns, plans, approvals, jobs, attempts, metrics and media persist.

For a 250-job run, restore fictional authorisations in **Settings**, select all eligible accounts in the builder and allocate a sufficient budget. A budget of ₹80,00,000 covers the seeded creator fees before any production allocation. Jobs are intentionally staggered. **Advance schedule** makes the pending simulated jobs due immediately. The **Settings** screen can pause the worker, stop publishing across both environments or reset simulation campaigns and their execution history. Reset preserves brands, uploaded assets and live campaigns.

## Configuration and tests

Copy `.env.example` to `.env` for optional providers. Set `RELAY_LLM_KEY`, `RELAY_LLM_MODEL` and, if needed, `RELAY_LLM_URL` to enable structured advice from an OpenAI-compatible provider. The model receives the campaign brief, objective, proposed creator count and blockers. Deterministic services retain approval authority and write the plan.

For the Instagram pilot, review [Meta setup](docs/instagram.md). Live publishing requires secure workspace configuration, valid scopes and rights, a public HTTPS media base and deliberate live confirmation.

Stop publishing in **Settings → Publishing control → Stop publishing**. This stops new jobs from being dispatched. A request already sent to Meta may complete. To stop the local worker and web server press Ctrl+C in their Terminal window. For Docker, use `docker compose stop`. Both preserve stored records.

```sh
python -m unittest discover -s tests -v
npm --prefix web run build
```

The OpenAPI operation catalog is served at [OpenAPI JSON](http://127.0.0.1:8765/api/v1/openapi.json). Dates entered without a timezone use Asia/Kolkata. Monetary API inputs use integer minor units. Cookie-authenticated writes require the `X-Relay-Action: 1` header.

See [Architecture and delivery notes](docs/architecture.md) for verified behavior, limitations and the production checklist.

## Network Intelligence

Open **Network Intelligence → Experiments**. Create a ten-agent experiment, choose an author, attach a creative if desired, and introduce an original post. Click **Start**. Inspect the discussion in **Conversations**, review decisions in **Activity Stream**, and explore connections in **Network Graph**. Add a second post on the same topic to inspect retrieved memory references. Export a run as JSON from its experiment panel. A 250-agent preset uses the same queue and stops at the configured action limit.

The local database contains agent identities, conversations, source notes, task decisions and metric snapshots. Simulation can use private workspace creatives selected by the operator. Simulation tasks never send requests to Instagram. New experiments prefill a positive token budget when a model is configured. Set it to zero for rules-only execution.

Optional model settings in the server and worker environment:

| Setting | Purpose |
| --- | --- |
| `RELAY_INTEL_URL` | OpenAI-compatible API base URL, such as `https://api.openai.com/v1`. |
| `RELAY_INTEL_KEY` | Provider credential stored in private environment configuration. |
| `RELAY_INTEL_MODEL` | Structured-output text model ID. |
| `RELAY_INTEL_VISION_MODEL` | Structured-output model ID that accepts images. |
| `RELAY_INTEL_INPUT_USD_PER_M` and `RELAY_INTEL_OUTPUT_USD_PER_M` | Optional rates for estimating model usage cost. |

For a remote provider, enter `RELAY_INTEL_KEY` in the private local `.env` next to this README. Keep it out of the UI, chat, and source control. Set `RELAY_INTEL_URL`, `RELAY_INTEL_MODEL`, and `RELAY_INTEL_VISION_MODEL` for that provider and reload the server and worker. A compatible endpoint must accept Chat Completions with JSON-object output. For accurate consumption reporting, the endpoint must return token usage.

Codex tasks reserve a 30,000-token per-call allowance to account for harness instructions. The Activity Stream records the actual token count reported by the CLI. In **Activity Stream**, expand a run to see the provider model, request and execution durations, input and output tokens, response ID when supplied, and structured result. Provider failures are labelled separately. Codex experiments with a positive token budget stop the affected task when there is no valid model decision. Rules-only experiments use a zero token budget. Install FFmpeg for video-frame sampling and Reel validation. Install `requirements-media.txt` for optional PDF extraction and S3 hosting.

In the Live environment, **Performance Intelligence** shows collection permissions and recorded provider snapshots. **Collect data** queues a bounded refresh for an eligible account. `RELAY_INTEL_LIVE_SYNC=1` enables hourly background collection. Comment replies require a verified incoming thread, a reviewed draft, `RELAY_INTEL_LIVE_REPLIES=1` and an explicit send action. Reply sending is disabled by default. Stored test-account grants may need to be expanded in Meta before these capabilities become available.

Campaigns support a single JPEG, a vertical MP4 Reel, or a 2–10-slide JPEG carousel when live credentials and HTTPS media hosting are available. Carousel slide order follows asset selection order and the first slide supplies the post caption. Each account has a separate job, and a recorded publish attempt prevents automatic replay after an uncertain outcome. The prototype has a 32 MB upload limit. Private S3-compatible hosting is supported for all three formats.

SQLite remains the local runtime. For a shared production deployment, migrate the relational schema and write claims to PostgreSQL, use stable HTTPS media storage, add operational monitoring and backups, and verify the app's reviewed Instagram scopes and live format capabilities with authorised test accounts.

### Headless Codex and RELAY MCP

Set `RELAY_INTEL_RUNTIME=codex` to run Intelligence decisions through `codex exec`. The pilot uses the installed CLI and an existing Codex sign-in. Check it with `codex login status`. Set `RELAY_CODEX_AUTH=chatgpt` to use saved sign-in and never pass an API key to Codex. In that mode, the separate Images API is disabled. Codex can still understand attached images and generate copy, and RELAY can create editorial cards and crops locally. If using an API-key setup, configure it through Codex’s `codex login --with-api-key` flow or provide `RELAY_CODEX_API_KEY` privately in the local `.env`. Keep API credentials out of chat and version control. `RELAY_CODEX_BIN`, `RELAY_CODEX_HOME`, `RELAY_CODEX_MODEL`, and `RELAY_CODEX_VISION_MODEL` select the local installation, runtime directory, and models.

From the RELAY directory and activated Python environment, run:

```sh
python -m relay.codex_orchestrate "Read the RELAY worker status and list recent experiments using the MCP tools."
```

The command starts headless Codex with RELAY as its configured local MCP server. It reads the same database as the pilot when `RELAY_DATA` points to that workspace. The stdio entry point for other MCP clients is `python -m relay.mcp_server` with the RELAY directory as its working directory. Treat that executable like a local operator console. It can inspect agents, creatives, campaign states and decisions, and create, fill, start, pause, or resume simulations. Instagram publishing and replies remain available through the existing workspace controls and are outside the MCP tool surface.

### Agent Chat for connected Instagram accounts

Open **Intelligence → Agent Chat**. Attach an existing creative or upload one, then ask Codex to create an editorial card, generate an image, crop an image, write a caption, or prepare a post for a connected account. Account settings hold each account’s persona, interests, audience and social group. The chat can delegate a brief to up to two editorial, audience or community specialists.

Review the actual caption and account in the chat card. **Confirm and schedule** queues an owned editorial post through the existing Instagram worker. **Confirm and send reply** sends a reply to a recorded incoming comment when the account has the comment permission and `RELAY_INTEL_LIVE_REPLIES=1`. A post defaults to a 12-hour account cooldown. Replies default to 3 minutes and accept 2–5 minutes. Chat scheduling spaces posts from accounts in the same named social group by 15 minutes and blocks a duplicate creative and caption for an individual account. Creative drafts can be prepared without a separate rights-review form. Sponsored or explicitly licensed assets use the existing campaign flow.
