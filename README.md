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

For the Instagram pilot, review [Meta setup](docs/instagram.md). The provider supports a single approved JPEG feed image with authorised Instagram professional accounts. Live publishing requires secure workspace configuration, valid scopes and rights, a public HTTPS media base and deliberate live confirmation.

Stop publishing in **Settings → Publishing control → Stop publishing**. This stops new jobs from being dispatched. A request already sent to Meta may complete. To stop the local worker and web server press Ctrl+C in their Terminal window. For Docker, use `docker compose stop`. Both preserve stored records.

```sh
python -m unittest discover -s tests -v
npm --prefix web run build
```

The OpenAPI operation catalog is served at [OpenAPI JSON](http://127.0.0.1:8765/api/v1/openapi.json). Dates entered without a timezone use Asia/Kolkata. Monetary API inputs use integer minor units. Cookie-authenticated writes require the `X-Relay-Action: 1` header.

See [Architecture and delivery notes](docs/architecture.md) for verified behavior, limitations and the production checklist.
