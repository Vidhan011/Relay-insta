# Architecture and delivery notes

The prototype is a React/Vite application served by Flask with a separate Python worker. SQLite runs in WAL mode and holds normalised records for campaigns, selected accounts, assets, plan versions, specialist decisions, approvals, assignments, jobs, attempts, metrics, OAuth connections and events. An initial migration is applied on startup. Media files are stored in the persistent data directory.

The browser calls versioned REST endpoints. Dashboards and execution screens poll stored records. Job claim, attempt creation, state updates and simulation metrics use transactions. The worker picks up due publications, records retry attempts and recovers expired leases. A unique job per assignment prevents duplicate enqueue. Uncertain Meta results are quarantined for manual investigation. A persisted heartbeat drives the console worker indicator.

A planning run snapshots the campaign and records structured outputs from eight deterministic specialist checks. Creator eligibility, compensation arithmetic, creative approval and scheduling preconditions are validated at multiple stages. An optional OpenAI-compatible adapter attaches advisory text to the saved plan. It has no publishing tools.

Simulation has fictional accounts, metric sources and external IDs. Optional fault scenarios cover provider failures, expired permissions, unavailable media formats and acceptance timeouts. Live publishing uses authorised Instagram connections and stores the genuine identifiers returned by Meta. Brands and the creative library are shared within the single workspace. Analytics, campaign listings, accounts, jobs and plan runs are filtered by environment.

## Verification

- The packaged startup dependencies and frontend build were installed in clean environments.
- The browser workflow created a new brand and campaign, uploaded and approved an image, selected creators, generated a plan, requested approval, approved, injected a transient failure and observed both simulated publications reach Verified. A service restart preserved the completed campaign and the printable report.
- All 13 backend tests passed. The suite exercises 250 unique simulations, persisted retries, workflow preconditions, media validation, reset behavior, rate limiting, budget enforcement, emergency stop and a Meta mock with one-time OAuth state, publishing, metrics and timeout quarantine.

## Prototype boundaries

- The app uses a single operator workspace and optional shared-password authentication. Enterprise tenancy, workspace roles, SSO and per-creator approval identity remain future work.
- SQLite and a single publishing worker suit the local prototype. Jobs and orchestration use polling. The Docker configuration is provided for portability and was not run in the development environment.
- The media workspace includes upload, previews, caption versions, image aspect conversion, approvals and download. Video transcoding, subtitle processing, carousel composition and AI media generation remain future work.
- The Meta pilot is scoped to one JPEG per publication. Credentialed verification against Meta, API quota validation, automated token refresh, supported historical insight sync and external revocation require additional release work.
- Reporting includes downloadable CSV and printable HTML. Cross-channel attribution, custom report schedules and separately generated server PDFs remain future work.
- Calendar views are read-only representations of the plan and job schedule. Editing dates in a draft or reviewable campaign invalidates the current plan and calls for regeneration.

## Production checklist

1. Add organisation boundaries and role-scoped access across campaigns, assets, creators, jobs and integrations. Use SSO and individually attributable approvals.
2. Migrate to PostgreSQL with managed backups, object storage and a durable queue sized for concurrent provider jobs.
3. Establish provider rate limits, token refresh, quota monitoring and reconciliation procedures. Validate supported formats and scopes in a credentialed staging environment.
4. Complete Meta App Review and establish operator and creator procedures for contract and partnership-label approval.
5. Add deployment health, audit retention, data restore drills and dependency scanning. Run browser, accessibility and concurrency regression tests in CI.
