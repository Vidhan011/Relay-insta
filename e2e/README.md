# RELAY console E2E (local + BrowserStack)

Browser tests for the RELAY web console. The suite runs one **agent per platform**, and agents run in parallel. Each agent gets:

- **its own RELAY server.** It has a fresh temp `RELAY_DATA`, a free loopback port, and the seeded demo data. Agents never share state.
- **a hermetic environment.** `.env` is not read (`PYTHON_DOTENV_DISABLED=1`), and every inherited `META_*`, `IG_*`, `INSTAGRAM_*`, `ANTHROPIC_*`, `RELAY_*` and `BROWSERSTACK_*` variable is dropped. `META_LIVE_ENABLED=0` and Claude is off. A test run can't reach Instagram or Claude.
- **its own browser.** That's local Playwright, or one BrowserStack session that reaches the agent's server through BrowserStack Local (`bs-local.com:<port>`).
- **a fresh browser context per scenario.** Scenarios run in order.

Only the simulation environment is exercised.

## Setup

```bash
.venv/bin/pip install -r requirements-e2e.txt
.venv/bin/python -m playwright install chromium firefox webkit   # local runs only
```

For BrowserStack, copy `e2e/.env.browserstack.example` to `e2e/.env.browserstack` (gitignored) and fill in your username and access key. You can export them in the shell instead.

## Run

```bash
.venv/bin/python -m e2e.run --list                                  # platforms + scenarios
.venv/bin/python -m e2e.run                                         # all local platforms, 2 agents
.venv/bin/python -m e2e.run --platforms local-chromium -k engagement --headed
.venv/bin/python -m e2e.run --provider browserstack                 # BrowserStack matrix
.venv/bin/python -m e2e.run --provider browserstack --platforms win11-chrome,macos-webkit --workers 2
```

| Flag | Meaning |
|---|---|
| `--workers N` | Parallel agents. BrowserStack default is `$BROWSERSTACK_PARALLELS` (else 2). Keep it within your plan's parallel limit. |
| `--retries N` | Re-run a failed scenario. A pass after a retry is reported as "passed after N attempts", so flakiness stays visible. |
| `-k text` | Only scenarios whose name contains `text` (repeatable). |
| `--keep-data` | Keep each agent's RELAY data directory for inspection. |
| `--no-tunnel` | Use an already-running BrowserStack Local tunnel. Set `BROWSERSTACK_LOCAL_IDENTIFIER` to its id (e.g. the one started by the BrowserStack GitHub Action). |

Exit codes: `0` all passed, `1` a scenario failed, `2` configuration or infrastructure error.

## Reports

`e2e/reports/<run-id>/` (gitignored) contains:

- `junit-<platform>.xml` per agent, for CI test reporting;
- `summary.json`;
- on failure: a full-page screenshot, a Playwright trace (local; open with `playwright show-trace`) and the agent's RELAY server log.

BrowserStack sessions are grouped under one build (`relay-e2e <sha> <time>` or `$BROWSERSTACK_BUILD_NAME`), and each session is marked passed or failed. The access key is redacted from reports, and network logs are off.

## Matrix

`e2e/platforms.yaml` holds the matrix: one row per agent. `mobile: true` emulates a phone viewport with touch in a desktop browser. It is not a real-device session.

## Adding a scenario

Add a function decorated with `@scenario` in `e2e/scenarios.py`. It receives a `Ctx` with:

- `page`, `base_url` and `platform`;
- `go(route)` and `nav(route)` (`nav` opens the mobile drawer when needed);
- `api(method, path, body)` for setup calls;
- `toast(text)`.

Pick data that no other scenario mutates. The harness's own unit tests are in `tests/test_e2e_harness.py`.

## Scope

This suite tests the RELAY application. `relay/browser_agent` (the supervised single-account Instagram agent) is deliberately not run here, and it should never be run on BrowserStack or in parallel across accounts.
