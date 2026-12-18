# Easypanel Deployment (EASYPANEL-001)

> **Candidate-specific guidance:** See [v0.8.0-rc.2 deployment and Elyder
> compatibility checklist](v0.8.0-rc.2-validation.md) before testing the
> candidate image. The release tag and GHCR image are not created by preparing
> these docs. Older validation evidence below remains historical.


This is the proven, canonical guide for deploying Sofias Memory on Easypanel
from the exact release image
`ghcr.io/kallbuloso/sofias-memory:0.4.0` — no build, no source checkout, no
`Dockerfile` is required on the Easypanel host. The Compose definition used is
[`deploy/easypanel/compose.yaml`](../../deploy/easypanel/compose.yaml), a
deployment-only variant of the root [`compose.yaml`](../../compose.yaml) with
the same three-service topology, database images, security posture, and
environment contract — the only differences are `image:` instead of `build:`,
and no host port published for `sofias-memory` (Easypanel routes its domain
directly to the container's internal port instead).

For maximum reproducibility, the published `0.4.0` image may optionally be
pinned by its GHCR digest instead of tag after publication. The canonical
`deploy/easypanel/compose.yaml` itself uses the exact version tag, not a digest;
see `docs/operations.md` §D for the general version/digest pinning policy.
Historical validation evidence below remains explicitly tied to the version that
was actually exercised and is not rewritten as if it had been run on `0.3.0`.

This guide does not repeat the general operational contract (migration
policy, backup/restore, rollback) — see [`docs/operations.md`](../operations.md)
for that. It only covers what is specific to installing on Easypanel.

**Key facts:**

- `DATABASE_MIGRATION_MODE` defaults to `auto` (ADR-0015): the application
  migrates a fresh or known-ancestor schema forward automatically, under a
  serialized advisory lock, as part of its own startup — no manual
  console-based migration step is required for the ordinary first-install/
  upgrade path (§4). Manual `alembic upgrade head` remains available via
  Easypanel's console for `DATABASE_MIGRATION_MODE=verify_only` or whenever
  an operator prefers explicit control.
- The three named volumes (`sofias_memory_postgres_data`,
  `sofias_memory_neo4j_data`, `sofias_memory_sources`) persist all durable
  state across restarts and redeploys.
- No host port is required (or published) for `postgres` or `neo4j` — only
  `sofias-memory`'s internal port 8000 is ever exposed, via the Easypanel
  domain.
- In `production` (the default `APP_ENV`), `/docs` and `/openapi.json`
  return `404` — the documentation surface does not exist outside
  `APP_ENV=dev`/`development` (SWAGGER-001).
- Every API endpoint other than `/health/live` and `/health/ready` requires
  the `X-API-Key` header.

## 1. Create the Compose service

In Easypanel: **New Project** → **Compose** (or add a Compose service to an
existing project). Two sources are valid:

**Option A — Git source (preferred for a normal install).**
`deploy/easypanel/compose.yaml` is committed to the repository, so Easypanel
can pull it directly:

```text
repository:    https://github.com/kallbuloso/sofias_memory
branch:        main
build path:    /
compose file:  deploy/easypanel/compose.yaml
```

A specific stable tag (e.g. `v0.4.0`) may be used instead of `main` for a
pinned, reproducible source reference.

**Option B — Inline Compose.** Select Easypanel's **Inline**/**paste Compose
content** source option and paste the full contents of
[`deploy/easypanel/compose.yaml`](../../deploy/easypanel/compose.yaml)
directly into the editor. This remains a valid choice — for example, when an
Easypanel instance has no outbound access to GitHub, or when trialing a local
edit before committing it.

## 2. Configure environment variables

Set the following in Easypanel's Compose environment editor (never commit
real values; `.env.example` documents the application's own `Settings`
shape for reference, but the variables below are the Compose-level
interpolation inputs `deploy/easypanel/compose.yaml` actually consumes):

Required (the stack refuses to start without these):

```text
API_KEY
DB_PASSWORD
DB_NEO4J_PASSWORD
LLM_API_KEY
COGNITIVE_IDEMPOTENCY_HMAC_KEY
```

Generate `API_KEY` with `scripts/generate_api_key.py` from a source checkout,
or any equivalent random 32+ character generator with the `sf-` prefix.
`DB_PASSWORD`/`DB_NEO4J_PASSWORD` should be strong, unique values distinct
from any other deployment. `COGNITIVE_IDEMPOTENCY_HMAC_KEY` must be a
separate high-entropy secret (minimum 32 characters, never reuse `API_KEY`
or any other secret) — it keys the non-reversible idempotency digest for
the Cognitive Memory (`/memories`) write endpoints and never appears in
the database, logs, or `/info`.

Optional but commonly set:

```text
EMBEDDING_API_KEY   # only if your embedding provider needs a separate key
LLM_MODEL, EMBEDDING_MODEL, EMBEDDING_DIMENSIONS  # if not using the defaults
```

Every other variable in `deploy/easypanel/compose.yaml` has a documented
default and does not need to be set for a first install.

## 3. Deploy — without a public domain yet

Deploy the stack now, but **do not configure/expose the Easypanel domain
yet** (skip step 5 for now) — confirm health first. `sofias-memory` has
`depends_on: condition: service_healthy` on both `postgres` and `neo4j`, so
it will not start running until both databases report healthy. Once it
starts, `DATABASE_MIGRATION_MODE=auto` (default) migrates a fresh schema to
head automatically as the first phase of its own startup bootstrap,
strictly before Neo4j bootstrap or the worker begin (ADR-0015) — no
separate `WORKER_ENABLED=false` workaround is needed to keep the worker
from touching a not-yet-migrated schema; the existing bootstrap ordering
already guarantees that.

Wait until Easypanel reports `postgres` and `neo4j` as healthy before
continuing.

## 4. Migration — automatic by default

Under the default `DATABASE_MIGRATION_MODE=auto` (ADR-0015), **no manual
migration step is required for a first install or for an ordinary upgrade
that adds new migrations.** `deploy/easypanel/compose.yaml` deliberately
has no separate auto-migration service or job of its own — the application
itself performs the migration, once, under a session-level PostgreSQL
advisory lock, as part of its own startup sequence, strictly before Neo4j
bootstrap or the worker begin claiming any work (§3). Simply finish
deploying (§1-§3) and wait for `/health/ready` (§5) — a fresh or
known-ancestor schema migrates to head automatically, with no browser
console step. See `docs/operations.md` §3 for the general contract this
follows.

**Manual migration remains fully supported** — via Easypanel's browser
console/terminal for the running `sofias-memory` container — for two
situations:

- `DATABASE_MIGRATION_MODE=verify_only` is set: this mode never invokes
  Alembic automatically under any circumstance; the application only
  verifies the schema is already at exact head, reporting `not_ready`
  otherwise. Use this when you need to inspect or validate a database
  (e.g. a restored historical backup) at its original revision before
  deciding to advance it (`docs/operations.md` §7).
- An operator prefers to control migration timing explicitly instead of
  relying on the automatic bootstrap.

To migrate manually in either case:

1. Open Easypanel's browser console/terminal for the running `sofias-memory`
   container (the exact UI affordance depends on your Easypanel version —
   look for a "Console," "Terminal," or "Shell" action on the service).
2. Inside that console, run directly (the release image already has its
   virtualenv's `bin/` on `PATH`, so no `uv run` prefix is needed):

   ```bash
   alembic upgrade head
   ```

3. Confirm the result:

   ```bash
   alembic current
   alembic heads
   ```

`alembic current` and `alembic heads` are read-only verification commands;
they never modify the schema and are always safe to run at any time,
including as a sanity check after an automatic migration.

**An unversioned-but-non-empty schema, multiple heads, a diverged/foreign
revision, or any other ambiguous state always fails closed, in both
modes** — the automatic bootstrap never guesses, stamps, or repairs such a
state; it requires the same manual investigation via console access as
before (`docs/operations.md` §3). Do not repeat manual migration merely
because Easypanel redeployed or recreated the `sofias-memory` Compose
service with its existing, already-migrated PostgreSQL volume intact.

### Upgrading an existing Easypanel deployment to v0.4.0

v0.4.0 adds migration `0014` (first-class durable procedural Skills). An
earlier release advanced the image without applying its migration first,
leaving the API fail-closed (`/health/ready` reporting `not_ready`) until the
schema caught up — do not repeat that here. For an **already-running**
Easypanel deployment (not a first install — skip §1-§3 above), upgrading to
v0.4.0 is:

1. Update the service's image to `ghcr.io/kallbuloso/sofias-memory:0.4.0` (or
   the pinned digest) — do **not** restart/redeploy the service yet.
2. Open the running (still-old-image) `sofias-memory` container's console and
   run `alembic upgrade head`, then confirm both `alembic current` and
   `alembic heads` report `0014 (head)`.
3. Redeploy/restart the `sofias-memory` service so it picks up the new image.
4. Confirm `/health/ready` reports `"status": "ready"` (step 5 below) before
   considering the upgrade complete.

This is the same general contract as `docs/operations.md` §4 (backup-first
upgrade procedure) — that document remains the authoritative, full
walkthrough; the four steps above are the Easypanel-specific shorthand for
this one release's migration.

**Historical note:** the four manual steps above are preserved as the exact
record of what this specific v0.4.0 upgrade required at the time (before
`DATABASE_MIGRATION_MODE` existed). Starting with v0.6.0
(ADR-0015), the default `DATABASE_MIGRATION_MODE=auto` performs this same
migration automatically as part of the target image's own startup — an
ordinary future upgrade under `auto` no longer needs this manual
console-based dance; see §4 above.

## 5. Confirm health, then configure the domain

Before exposing any public domain, confirm readiness using Easypanel's
internal network or a temporary port-forward/console `curl`:

```bash
curl -sS http://localhost:8000/health/live
curl -sS http://localhost:8000/health/ready
```

`/health/ready` must report `"status": "ready"` with all three checks
(`postgres`, `neo4j`, `worker`) ready. Only once this passes, configure the
Easypanel domain/routing for this project:

- **Service**: `sofias-memory`
- **Port**: `8000`
- **Protocol**: `HTTP`

Do not expose `postgres` or `neo4j` on any Easypanel domain or host port —
`deploy/easypanel/compose.yaml` never publishes a host port for either, and
the only intended public surface is the application's HTTP domain.

## 6. Verify the deployment via the public domain

Using the domain Easypanel assigned (`$DOMAIN` below):

```bash
curl -sS "https://$DOMAIN/health/live"
curl -sS "https://$DOMAIN/health/ready"
curl -sS -H "X-API-Key: $API_KEY" "https://$DOMAIN/api/v1/info"
```

## 7. Verify production Swagger/OpenAPI behavior

`APP_ENV` defaults to `production` in `deploy/easypanel/compose.yaml`
(matching the canonical Compose default), so the documentation surface must
be entirely absent:

```bash
curl -sS -o /dev/null -w "%{http_code}\n" "https://$DOMAIN/docs"        # expect 404
curl -sS -o /dev/null -w "%{http_code}\n" "https://$DOMAIN/openapi.json" # expect 404
```

Both must return `404`, not an auth error — the routes are genuinely not
registered outside `APP_ENV=dev`/`development` (SWAGGER-001).

## 8. Production smoke

From a machine with network access to the deployed domain and a real LLM/
embedding provider configured, run the packaged smoke script from a source
checkout (see `docs/operations.md` §12.H for the full contract):

```bash
SOFIAS_MEMORY_API_KEY="$API_KEY" uv run python scripts/production_smoke.py \
  --base-url "https://$DOMAIN"
```

A `PRODUCTION SMOKE PASS` confirms Remember, Cognify (via `mode=full`),
Recall, and administrative Dataset delete are all functioning end-to-end
against the real deployment.

## Validation evidence

This procedure has been executed against a real Easypanel deployment, not
merely reviewed:

- Full installation (§1-§7) PASS, including `/health/live`, `/health/ready`
  with PostgreSQL, Neo4j, and the worker all reported ready, and
  `/api/v1/info` reporting the running version under `production`.
- `v0.1.2-rc.1`'s complete `production_smoke.py` suite PASS end to end
  (Remember, Cognify, Recall).
- A fresh administrative Dataset DELETE PASS.
- A Dataset left `failed`/`deleting` by the `v0.1.1` production incident
  that motivated the `v0.1.2` fix was recovered to `Dataset.status=DELETED`
  through the supported run retry flow (`POST /api/v1/runs/{run_id}/retry`)
  — with no manual PostgreSQL, Neo4j, `graph_outbox`, or filesystem repair.
