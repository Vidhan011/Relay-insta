# Architecture and delivery notes

The prototype is a React/Vite application served by Flask with a separate Python worker. SQLite runs in WAL mode and holds normalised records for campaigns, selected accounts, assets, plan versions, specialist decisions, approvals, assignments, jobs, attempts, metrics, Instagram (instagrapi) connections and events. Migrations in `relay/migrations/` are applied on startup (currently through 010). Media files are stored in the persistent data directory.

The browser calls versioned REST endpoints. Dashboards and execution screens poll stored records. Job claim, attempt creation, state updates and simulation metrics use transactions. The worker picks up due publications, records retry attempts and recovers expired leases. A unique job per assignment prevents duplicate enqueue. Uncertain Instagram results are quarantined for manual investigation. A persisted heartbeat drives the console worker indicator.

## Campaign workspaces

Each campaign opens on a storyboard. Posts specify an account, caption, media and time. Missing media or dates block plan approval. Explicit posts replace automatic distribution for their accounts. Other selected accounts still use the campaign creative pool. Each scheduled post incurs its own creator fee unless editorial. A caption change creates a draft media version and preserves the original approval. Migration 009 preserves assignment IDs and allows multiple posts on the same account.

The timeline combines storyboard cards, assignments, verified jobs, and engagement records matched by account and media ID. Post and comment writers have separate campaign instructions. A writer can create a single draft or pass the new caption to a comment writer. Both drafts and any new settings commit in one transaction after validation. Claude calls happen outside the write transaction. Simulations can also use local text templates with `{campaign}`, `{brand}`, `{brief}`, `{account}` and, for comments, `{post}`. The canvas **Run now** action advances one simulation job and its approved comments. It never starts a live job or approves drafts. Only a person can approve a storyboard comment for delivery. When the time arrives, the engagement worker checks the corresponding job for verification before handing off the comment in a write transaction. Editing the parent post resets comment approvals.

## Campaign lifecycle

Both the campaign builder and Content Studio create drafts. The worker reads selected accounts and creatives when it processes a queued version. `relay/planning.py` takes those records, permission results and a timestamp. It evaluates publication rules, ranks the audience fit, excludes unavailable accounts, checks media rights for each scheduled IST day, fits slots into the window, allocates fees in minor currency units, proposes distribution and consolidates blockers. The worker stores the decisions and assignments together in one transaction. A blocked plan can include partial proposals for review.

`relay/lifecycle.py` supplies the available actions and guidance returned in the campaign detail response under `workflow`. The console and assistant use that same state. Edits and regeneration supersede pending requests. Previous runs remain in run history. The console sends `run_id` on campaign commands so that a stale review receives HTTP 409. Existing API clients may omit it to act on the latest version.

`relay/workflow.py` checks the current approval, permissions, rights, assignment count and costs before queueing. Live start and schedule still require explicit confirmation. The worker checks permissions and media again at dispatch.

An optional Claude adapter (`relay/studio/claude.py`) attaches advisory text to the saved plan and drafts Content Studio posts. Every call requests schema-constrained JSON with adaptive thinking and server-side refusal fallbacks. It has no publishing tools.

Content Studio (`relay/studio/`) stores voice profiles, narrative arcs, drafts and drafting tasks in SQLite. The worker runs drafting and engagement polling on a separate thread, so a slow model call never delays a due publication. Drafts become ordinary creatives, campaigns and jobs, so every existing approval, rights, disclosure and emergency-stop check applies.

Simulation has fictional accounts, metric sources and external IDs. Optional fault scenarios cover provider failures, expired permissions, unavailable media formats and acceptance timeouts. Live publishing uses Instagram connections authenticated with instagrapi (username/password, with the session blob stored encrypted per connection) and stores the identifiers returned by Instagram. Brands and the creative library are shared within the single workspace. Analytics, campaign listings, accounts, jobs and plan runs are filtered by environment.

## Verification

- The packaged startup dependencies and frontend build were installed in clean environments.
- The browser workflow created a new brand and campaign, uploaded and approved an image, selected creators, generated a plan, requested approval, approved, injected a transient failure and observed both simulated publications reach Verified. A service restart preserved the completed campaign and the printable report.
- All 33 backend tests passed. The suite exercises 250 unique simulations, persisted retries, workflow preconditions, media validation, reset behavior, rate limiting, budget enforcement, emergency stop, and the instagrapi live path with mocked clients: password connect, session reuse, publishing with AI labels, engagement replies, and timeout quarantine.

## Prototype boundaries

- The app uses a single operator workspace and optional shared-password authentication. Enterprise tenancy, workspace roles, SSO and per-creator approval identity remain future work.
- SQLite and a single publishing worker suit the local prototype. Jobs and orchestration use polling. The Docker configuration is provided for portability and was not run in the development environment.
- The media workspace includes upload, previews, caption versions, image aspect conversion, approvals and download. Video transcoding, subtitle processing, carousel composition and AI media generation remain future work.
- The Instagram pilot is scoped to one JPEG per publication. Credentialed verification against Instagram, API quota validation, supported historical insight sync and external revocation require additional release work.
- Reporting includes downloadable CSV and printable HTML. Cross-channel attribution, custom report schedules and separately generated server PDFs remain future work.
- Calendar views are read-only representations of the plan and job schedule. Editing dates in a draft or reviewable campaign invalidates the current plan and calls for regeneration.

## Production checklist

1. Add organisation boundaries and role-scoped access across campaigns, assets, creators, jobs and integrations. Use SSO and individually attributable approvals.
2. Migrate to PostgreSQL with managed backups, object storage and a durable queue sized for concurrent provider jobs.
3. Establish provider rate limits, token refresh, quota monitoring and reconciliation procedures. Validate supported formats and scopes in a credentialed staging environment.
4. Establish operator and creator procedures for contract and partnership-label approval. The integration uses Instagram's private API via instagrapi, not the Graph API, so there is no Meta app review path; evaluate its risk before real-world use.
5. Add deployment health, audit retention, data restore drills and dependency scanning. Run browser, accessibility and concurrency regression tests in CI.
