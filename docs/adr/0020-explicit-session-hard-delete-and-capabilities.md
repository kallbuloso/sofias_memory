# ADR-0020: Explicit Session Hard Delete and Capability Negotiation

## Status

accepted

## Context

ADR-0012 defined durable first-class Sessions, SessionEntries, explicit
archive/restore, and FK deletion policies, but intentionally omitted public
Session hard delete in v0.3.0. A voice assistant needs to persist each
conversation as SessionEntries and permanently delete one conversation,
without deleting independent long-term Knowledge and Cognitive Memory.
Consumers already negotiate Cognitive and Contextual memory support at
`GET /api/v1/info`; Sessions need the same feature handshake.

## Decision

### Precise supersession

This ADR supersedes **only** ADR-0012's historical v0.3.0 restriction
against public Session hard deletion and adds Sessions compatibility
negotiation. Other ADR-0012 decisions remain intact, including identities,
archive/restore admission semantics, external_id replay, PostgreSQL authority,
separation from Knowledge, and absence of Neo4j projection.

### Sessions contract v1

`GET /api/v1/info` adds `contracts.sessions = "1"` and appends, after
the existing feature capability groups, exactly:

```text
sessions.write
sessions.read
sessions.archive
sessions.delete
```

Write covers POST Session and POST SessionEntry with current external_id
idempotency semantics. Read covers GET/list, exact session_id/status filters
and paginated SessionEntries (asc/desc). Archive covers archive and restore.
Delete covers the synchronous endpoint below. Feature contract versions and
capabilities, not SemVer, define compatibility.

### Synchronous hard delete

`DELETE /api/v1/sessions/{session_uuid}` requires `X-API-Key`.
Success returns **204 No Content**, empty body, consistent with other
synchronous DELETE routes. Missing/already-deleted Session yields
`404 SESSION_NOT_FOUND` with the standard error envelope; deletion is not
resource-state idempotent. Both active and archived Sessions are eligible.

The server locks the Session row inside one PostgreSQL transaction to
serialize against Session-bound writes. Before deleting the row, it clears
the non-FK `queries.session_context_entry_ids` arrays for all Queries
associated to the Session. Deleting the row applies the existing FK rules:

- `session_entries.session_id`: `ON DELETE CASCADE`;
- `agent_sessions.session_id`: `ON DELETE CASCADE`;
- `queries.session_id`: `ON DELETE SET NULL`;
- `pipeline_runs.session_id`: `ON DELETE SET NULL`.

After commit Session and SessionEntry API reads cannot return the deleted
content. Query provenance returns `session_uuid=null` and
`session_context=[]`; the public Run read surface returns
`session_uuid=null`. No Neo4j call, graph_outbox event, memory Forget,
new PipelineRun or Alembic migration is introduced.

### Independent audit and erasure boundary

Queries and PipelineRuns are not deleted. Their independent audit fields
(including `queries.query_text`, `queries.answer` and PipelineRun
operational input) are not scrubbed by Session deletion; these may
independently repeat text once present in a Session. The target resource
of this operation is the Session domain, **not** whole-instance PII
erasure. Knowledge/Source/Document/Chunk data ingested through Remember,
Cognitive Memory, Episodes and Context Checkpoints remain unaffected.
Consumers needing broader erasure must invoke separately authorized
operations for the relevant domains.

Already-admitted PipelineRuns are not cancelled. Historical textual
session identifiers in legacy payloads are not treated as first-class
Session FKs. A newly created Session may reuse the same external
`session_id`, but receives a distinct `session_uuid` without resurrecting
deleted entries or previous associations.

## Consequences

- A consumer can explicitly remove one conversation's temporal history
  without deleting Knowledge or independent operation audit.
- Machine clients can feature-negotiate Sessions v1 in addition to prior
  Cognitive and Contextual Project Memory contracts.
- The existing PostgreSQL-only, single-user and no-Agent-Runtime
  architecture is unchanged.
- Operational documentation must not imply this endpoint is an all-domain
  privacy erasure or a substitute for Cognitive/Knowledge Forget.
