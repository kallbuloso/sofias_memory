"""OpenAPI contract audit (SM-516 SS 45-46, AGENTS.md SS 12).

Fails if a prohibited route surface, an exposed secret default/example, or a
provider/DB/Neo4j configuration schema ever appears in the generated
OpenAPI document -- the one place a new route or a leaked example value
would be caught before it ships.
"""

from __future__ import annotations

import json

from sofias_memory.app import create_app
from sofias_memory.config import Settings

EXPECTED_API_KEY = "sf-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
DATABASE_URL = "postgresql+asyncpg://sofias_memory:fake-db-password@postgres:5432/sofias_memory"
NEO4J_PASSWORD = "fake-neo4j-password"
LLM_API_KEY = "sk-fake-test-key"
COGNITIVE_IDEMPOTENCY_HMAC_KEY = "test-cognitive-idempotency-hmac-key-0123456789abcdef"

FORBIDDEN_PATH_PREFIXES = (
    "/auth",
    "/login",
    "/register",
    "/users",
    "/roles",
    "/permissions",
    "/settings",
    "/configuration",
    "/sync",
    "/cypher",
    "/debug",
    "/metrics",
    "/api-keys",
    "/cloud",
    "/serve",
    "/push",
    "/slack",
    "/integrations",
    "/proposals",
    "/api/v1/metrics",
    "/debug/metrics",
    "/admin/metrics",
)
# `/agents` (management) exists since v0.4.0/ADR-0014/SM-802 and is no longer
# forbidden -- see test_agent_management_routes_present_with_exact_methods
# and test_agent_runtime_and_association_paths_explicitly_absent below,
# which narrowly re-forbid every runtime-shaped or not-yet-implemented
# `/agents/**` path instead of the whole prefix. `/agents/{agent_uuid}/skills`
# (SM-803, list/set/remove) and `/agents/{agent_uuid}/sessions` (SM-804,
# list/set/remove) are legitimate management association surfaces as of
# this release -- removed from this forbidden list accordingly; they are
# proven present with exact methods by
# test_agent_skill_association_routes_present_with_exact_methods and
# test_agent_session_association_routes_present_with_exact_methods below.

AGENT_RUNTIME_AND_ASSOCIATION_FORBIDDEN_PATHS = (
    "/api/v1/agents/resolve",
    "/api/v1/agents/{agent_uuid}/run",
    "/api/v1/agents/{agent_uuid}/execute",
    "/api/v1/agents/{agent_uuid}/chat",
    "/api/v1/agents/{agent_uuid}/respond",
    "/api/v1/agents/{agent_uuid}/complete",
    "/api/v1/agents/{agent_uuid}/invoke",
    "/api/v1/agents/{agent_uuid}/tools",
    "/api/v1/agents/{agent_uuid}/skills/resolve",
    "/api/v1/agents/{agent_uuid}/sessions/resolve",
    "/api/v1/sessions/{session_uuid}/agents",
)
"""SM-802/SM-803/SM-804 scope: exactly twelve Agent operations (six
management + three Agent<->Skill association + three Agent<->Session
association). `/agents/resolve`, `/agents/{agent_uuid}/skills/resolve`,
`/agents/{agent_uuid}/sessions/resolve`, the reverse
`/sessions/{session_uuid}/agents` listing, and any execution/tool/runtime-
shaped path are permanently out of scope (Feature Contract SS 17-18, 22,
38-39; ADR-0014 Agent<->Session SS)."""

EXPECTED_RUN_ROUTES = (
    ("GET", "/api/v1/runs"),
    ("GET", "/api/v1/runs/{run_id}"),
    ("POST", "/api/v1/runs/{run_id}/retry"),
    ("POST", "/api/v1/runs/{run_id}/cancel"),
)

EXPECTED_HEALTH_ROUTES = (
    ("GET", "/health/live"),
    ("GET", "/health/ready"),
)

SECRET_VALUES = (
    EXPECTED_API_KEY,
    DATABASE_URL,
    NEO4J_PASSWORD,
    LLM_API_KEY,
    COGNITIVE_IDEMPOTENCY_HMAC_KEY,
    "fake-db-password",
)


def make_settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        api_key=EXPECTED_API_KEY,
        database_url=DATABASE_URL,
        neo4j_password=NEO4J_PASSWORD,
        llm_api_key=LLM_API_KEY,
        cognitive_idempotency_hmac_key=COGNITIVE_IDEMPOTENCY_HMAC_KEY,
        app_name="Sofias Memory Test",
        app_version="9.8.7",
        app_env="test",
    )


def openapi_schema() -> dict[str, object]:
    app = create_app(make_settings())
    return app.openapi()


def test_no_forbidden_route_prefix_appears() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    offenders = [
        path
        for path in paths
        if any(
            path == prefix or path.startswith(prefix.rstrip("/") + "/")
            for prefix in FORBIDDEN_PATH_PREFIXES
        )
        or path in FORBIDDEN_PATH_PREFIXES
    ]
    assert offenders == []


def test_health_routes_present_and_exempt_from_api_key() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for method, path in EXPECTED_HEALTH_ROUTES:
        assert path in paths, f"missing expected health route: {path}"
        operation = paths[path][method.lower()]
        security = operation.get("security")
        assert security in (None, []), f"{method} {path} must not require X-API-Key"


def test_runs_routes_present() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for method, path in EXPECTED_RUN_ROUTES:
        assert path in paths, f"missing expected run route: {path}"
        assert method.lower() in paths[path], f"missing {method} on {path}"


def test_dataset_delete_route_present() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert "/api/v1/datasets/{dataset_id}" in paths
    assert "delete" in paths["/api/v1/datasets/{dataset_id}"]


def test_session_management_routes_present_with_exact_methods() -> None:
    """ADR-0020: additive DELETE is the sole new Session management method."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/sessions"]) == {"get", "post"}
    assert set(paths["/api/v1/sessions/{session_uuid}"]) == {"get", "patch", "delete"}
    assert set(paths["/api/v1/sessions/{session_uuid}/archive"]) == {"post"}
    assert set(paths["/api/v1/sessions/{session_uuid}/restore"]) == {"post"}


def test_session_entry_routes_present_with_exact_methods_and_no_mutation() -> None:
    """SM-603: append-only SessionEntry API plus the lightweight Session
    query-history projection. No PATCH/DELETE surface of any kind, at the
    item or collection level, is ever introduced for SessionEntry."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/sessions/{session_uuid}/entries"]) == {"get", "post"}
    assert set(paths["/api/v1/sessions/{session_uuid}/queries"]) == {"get"}
    assert "/api/v1/sessions/{session_uuid}/entries/{entry_id}" not in paths

    for path, operations in paths.items():
        if path.startswith("/api/v1/sessions/{session_uuid}/entries"):
            assert "patch" not in operations
            assert "delete" not in operations
            assert "put" not in operations


def test_recall_session_context_surface_is_present() -> None:
    """SM-604: `include_session_context` is a first-class, documented
    RecallRequest field (opt-in, default false) -- the SM-603 guard that
    asserted this surface did not exist yet is superseded by this positive
    contract."""

    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)
    recall_request = schemas["RecallRequest"]
    assert isinstance(recall_request, dict)
    properties = recall_request["properties"]
    assert isinstance(properties, dict)

    include_session_context = properties["include_session_context"]
    assert include_session_context["default"] is False
    assert include_session_context["type"] == "boolean"
    assert "session_id" in properties

    recall_result = schemas["RecallResult"]
    assert isinstance(recall_result, dict)
    assert "session_uuid" in recall_result["properties"]

    query_provenance_result = schemas["QueryProvenanceResult"]
    assert isinstance(query_provenance_result, dict)
    assert "session_uuid" in query_provenance_result["properties"]
    assert "session_context" in query_provenance_result["properties"]
    assert "SessionContextProvenanceItem" in schemas


def test_remember_and_runs_session_uuid_surface_is_additive_only() -> None:
    """SM-605/SM-606: `session_uuid` on RememberTextResult/RunSummaryResult
    and the `session_uuid` filter on `GET /runs` are purely additive --
    nullable/optional, never a new requirement for a legacy caller."""

    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)
    paths = schema["paths"]
    assert isinstance(paths, dict)

    remember_result = schemas["RememberTextResult"]
    assert isinstance(remember_result, dict)
    assert "session_uuid" in remember_result["properties"]
    assert "session_uuid" not in remember_result.get("required", [])

    run_summary = schemas["RunSummaryResult"]
    assert isinstance(run_summary, dict)
    assert "session_uuid" in run_summary["properties"]
    assert "session_uuid" not in run_summary.get("required", [])

    run_list_params = paths["/api/v1/runs"]["get"]["parameters"]
    session_uuid_params = [p for p in run_list_params if p["name"] == "session_uuid"]
    assert len(session_uuid_params) == 1
    assert session_uuid_params[0]["required"] is False

    # Public API filters by the structural session_uuid FK, never by the
    # textual session_id used on write endpoints.
    assert "session_id" not in {p["name"] for p in run_list_params}


def test_session_delete_is_exclusive_without_any_generic_purge_surface() -> None:
    """ADR-0020 adds one precise Session DELETE, never an Entry DELETE or Forget alias."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    session_path = "/api/v1/sessions/{session_uuid}"
    assert "delete" in paths[session_path]
    responses = paths[session_path]["delete"]["responses"]
    assert "204" in responses
    assert "404" in responses
    assert "/api/v1/sessions/{session_uuid}/purge" not in paths
    assert "/api/v1/sessions/{session_uuid}/entries/{entry_id}" not in paths
    for route, operations in paths.items():
        if route.startswith("/api/v1/sessions") and route != session_path:
            assert "delete" not in operations, route


def test_skill_management_routes_present_with_exact_methods() -> None:
    """SM-702 scope: Skill management + immutable SkillRevision create/read,
    archive/restore, and current_revision rollback. SkillRevision itself
    gains no PATCH/DELETE (SM-701/SS 4.2: a revision is immutable once
    created) -- including the SM-703 import/export surface added below."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/skills"]) == {"get", "post"}
    assert set(paths["/api/v1/skills/{skill_uuid}"]) == {"get", "patch"}
    assert "delete" not in paths["/api/v1/skills/{skill_uuid}"]
    assert set(paths["/api/v1/skills/{skill_uuid}/archive"]) == {"post"}
    assert set(paths["/api/v1/skills/{skill_uuid}/restore"]) == {"post"}
    assert set(paths["/api/v1/skills/{skill_uuid}/revisions"]) == {"get", "post"}
    assert set(paths["/api/v1/skills/{skill_uuid}/revisions/{revision}"]) == {"get"}

    for path, operations in paths.items():
        if path.startswith("/api/v1/skills/{skill_uuid}/revisions"):
            assert "patch" not in operations, path
            assert "delete" not in operations, path
            assert "put" not in operations, path


def test_skill_import_export_resolve_surface_present_no_extra_routes() -> None:
    """SM-703 scope: standalone SKILL.md import/export, exactly the three
    routes the Feature Contract froze -- no bundled package, no fourth
    import/export route. SM-704 scope: exactly one new operation,
    `POST /skills/resolve` -- no bundled/tool-execution surface added
    alongside it."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/skills/import"]) == {"post"}
    assert set(paths["/api/v1/skills/{skill_uuid}/revisions/import"]) == {"post"}
    assert set(paths["/api/v1/skills/{skill_uuid}/revisions/{revision}/export"]) == {"get"}
    assert set(paths["/api/v1/skills/resolve"]) == {"post"}

    assert "/api/v1/skills/export" not in paths
    assert "/api/v1/skills/{skill_uuid}/export" not in paths
    assert "/api/v1/skills/{skill_uuid}/import" not in paths
    assert "/api/v1/skills/{skill_uuid}/resolve" not in paths


def test_skill_result_shape_never_exposes_procedure_or_internal_ids() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    skill_result = schemas["SkillResult"]
    assert isinstance(skill_result, dict)
    skill_properties = skill_result["properties"]
    assert "procedure" not in skill_properties
    assert "resolution_embedding" not in skill_properties
    assert "content_sha256" not in skill_properties

    revision_list_item = schemas["SkillRevisionListItem"]
    assert isinstance(revision_list_item, dict)
    revision_list_properties = revision_list_item["properties"]
    assert "procedure" not in revision_list_properties
    assert "metadata" not in revision_list_properties

    revision_result = schemas["SkillRevisionResult"]
    assert isinstance(revision_result, dict)
    assert "procedure" in revision_result["properties"]
    assert "resolution_embedding" not in revision_result["properties"]

    skill_create_request = schemas["SkillCreateRequest"]
    assert isinstance(skill_create_request, dict)
    assert "procedure" in skill_create_request["properties"]

    skill_update_request = schemas["SkillUpdateRequest"]
    assert isinstance(skill_update_request, dict)
    assert set(skill_update_request["properties"]) == {"current_revision"}

    skill_resolve_match = schemas["SkillResolveMatch"]
    assert isinstance(skill_resolve_match, dict)
    resolve_properties = skill_resolve_match["properties"]
    assert set(resolve_properties) == {
        "skill_uuid",
        "name",
        "description",
        "current_revision",
        "tags",
        "declared_tools",
        "compatibility",
        "score",
    }
    assert "procedure" not in resolve_properties
    assert "metadata" not in resolve_properties
    assert "license" not in resolve_properties
    assert "content_sha256" not in resolve_properties
    assert "resolution_embedding" not in resolve_properties
    assert "archived_at" not in resolve_properties
    assert "created_at" not in resolve_properties
    assert "updated_at" not in resolve_properties


def test_agent_management_routes_present_with_exact_methods() -> None:
    """SM-802 scope: exactly six Agent management operations -- create/list/
    get/PATCH/archive/restore. No resolve or execution-shaped route exists."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/agents"]) == {"get", "post"}
    assert set(paths["/api/v1/agents/{agent_uuid}"]) == {"get", "patch"}
    assert "delete" not in paths["/api/v1/agents/{agent_uuid}"]
    assert set(paths["/api/v1/agents/{agent_uuid}/archive"]) == {"post"}
    assert set(paths["/api/v1/agents/{agent_uuid}/restore"]) == {"post"}


def test_agent_skill_association_routes_present_with_exact_methods() -> None:
    """SM-803 scope: exactly three Agent<->Skill association operations --
    list/set/remove. No resolve, no bulk/collection-level PUT or DELETE."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/agents/{agent_uuid}/skills"]) == {"get"}
    assert set(paths["/api/v1/agents/{agent_uuid}/skills/{skill_uuid}"]) == {"put", "delete"}
    assert "post" not in paths["/api/v1/agents/{agent_uuid}/skills"]
    assert "patch" not in paths["/api/v1/agents/{agent_uuid}/skills/{skill_uuid}"]


def test_agent_session_association_routes_present_with_exact_methods() -> None:
    """SM-804 scope: exactly three Agent<->Session association operations --
    list/set/remove. No resolve, no bulk/collection-level PUT or DELETE, no
    reverse `/sessions/{session_uuid}/agents` listing."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/agents/{agent_uuid}/sessions"]) == {"get"}
    assert set(paths["/api/v1/agents/{agent_uuid}/sessions/{session_uuid}"]) == {"put", "delete"}
    assert "post" not in paths["/api/v1/agents/{agent_uuid}/sessions"]
    assert "patch" not in paths["/api/v1/agents/{agent_uuid}/sessions/{session_uuid}"]


def test_agent_total_operation_count_is_exactly_twelve() -> None:
    """SM-802 (6 management) + SM-803 (3 Skill association) + SM-804 (3
    Session association) = 12. Not 9, not more than 12 -- no association
    endpoint beyond Agent<->Skill/Agent<->Session exists yet."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    agent_paths = {path for path in paths if path.startswith("/api/v1/agents")}
    assert agent_paths == {
        "/api/v1/agents",
        "/api/v1/agents/{agent_uuid}",
        "/api/v1/agents/{agent_uuid}/archive",
        "/api/v1/agents/{agent_uuid}/restore",
        "/api/v1/agents/{agent_uuid}/skills",
        "/api/v1/agents/{agent_uuid}/skills/{skill_uuid}",
        "/api/v1/agents/{agent_uuid}/sessions",
        "/api/v1/agents/{agent_uuid}/sessions/{session_uuid}",
    }
    operation_count = sum(len(paths[path]) for path in agent_paths)
    assert operation_count == 12


def test_agent_runtime_and_association_paths_explicitly_absent() -> None:
    """`/agents` management being permitted is not the same as an arbitrary
    `/agents/**` route being permitted: every runtime/tool-execution-shaped
    path and every not-yet-implemented association/resolve path must still
    be absent, even though the generic forbidden-prefix test no longer
    catches `/agents` as a whole."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for forbidden_path in AGENT_RUNTIME_AND_ASSOCIATION_FORBIDDEN_PATHS:
        assert forbidden_path not in paths, forbidden_path


def test_agent_result_shape_never_exposes_name_or_status_in_patch() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    agent_update_request = schemas["AgentUpdateRequest"]
    assert isinstance(agent_update_request, dict)
    assert set(agent_update_request["properties"]) == {
        "display_name",
        "description",
        "instructions",
        "metadata",
    }

    agent_result = schemas["AgentResult"]
    assert isinstance(agent_result, dict)
    assert set(agent_result["properties"]) == {
        "agent_uuid",
        "name",
        "display_name",
        "description",
        "instructions",
        "metadata",
        "status",
        "created_at",
        "updated_at",
        "archived_at",
    }

    agent_list_item = schemas["AgentListItem"]
    assert isinstance(agent_list_item, dict)
    list_item_properties = set(agent_list_item["properties"])
    assert list_item_properties == {
        "agent_uuid",
        "name",
        "display_name",
        "description",
        "status",
        "created_at",
        "updated_at",
        "archived_at",
    }
    assert "instructions" not in list_item_properties
    assert "metadata" not in list_item_properties


def test_agent_skill_result_shape_never_exposes_procedure_or_internal_ids() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    agent_skill_result = schemas["AgentSkillResult"]
    assert isinstance(agent_skill_result, dict)
    result_properties = set(agent_skill_result["properties"])
    assert result_properties == {
        "skill_uuid",
        "name",
        "status",
        "current_revision",
        "pinned_revision",
        "effective_revision",
        "description",
        "tags",
        "declared_tools",
        "compatibility",
        "association_created_at",
    }
    assert "procedure" not in result_properties
    assert "resolution_embedding" not in result_properties
    assert "metadata" not in result_properties
    assert "license" not in result_properties
    assert "content_sha256" not in result_properties
    assert "pinned_revision_id" not in result_properties

    agent_skill_set_request = schemas["AgentSkillSetRequest"]
    assert isinstance(agent_skill_set_request, dict)
    assert set(agent_skill_set_request["properties"]) == {"pinned_revision"}


def test_agent_session_result_shape_never_exposes_transcript_or_content() -> None:
    """`agent_sessions` is a current explicit management association only --
    the response shape must never leak SessionEntry/Query/PipelineRun
    content, any role, or any Session field beyond this association's own
    disclosure set."""

    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    agent_session_result = schemas["AgentSessionResult"]
    assert isinstance(agent_session_result, dict)
    result_properties = set(agent_session_result["properties"])
    assert result_properties == {
        "session_uuid",
        "session_id",
        "name",
        "status",
        "association_created_at",
    }
    for forbidden in (
        "entries",
        "session_entries",
        "content",
        "role",
        "queries",
        "pipeline_runs",
        "context",
        "transcript",
        "metadata",
        "created_at",
        "updated_at",
        "archived_at",
    ):
        assert forbidden not in result_properties

    agent_session_list_result = schemas["AgentSessionListResult"]
    assert isinstance(agent_session_list_result, dict)
    assert set(agent_session_list_result["properties"]) == {"items"}


def test_private_routes_require_api_key_security() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    exempt = {path for _method, path in EXPECTED_HEALTH_ROUTES}
    for path, operations in paths.items():
        if path in exempt:
            continue
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            assert operation.get("security"), (
                f"{method.upper()} {path} is missing X-API-Key security"
            )


def test_no_secret_value_appears_anywhere_in_schema() -> None:
    serialized = json.dumps(openapi_schema())
    for secret in SECRET_VALUES:
        assert secret not in serialized, f"secret value leaked into OpenAPI schema: {secret!r}"


def test_memories_routes_present_with_exact_methods() -> None:
    """SM-1004 scope: exactly Create + Get + Recall + Supersede + Forget --
    the full v0.7 Cognitive Memory mutable lifecycle. No PATCH, no other
    `/memories/**` route of any kind."""

    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    assert set(paths["/api/v1/memories"]) == {"post"}
    assert set(paths["/api/v1/memories/{memory_id}"]) == {"get"}
    assert set(paths["/api/v1/memories/recall"]) == {"post"}
    assert set(paths["/api/v1/memories/{memory_id}/supersede"]) == {"post"}
    assert set(paths["/api/v1/memories/{memory_id}/forget"]) == {"post"}
    assert "patch" not in paths["/api/v1/memories/{memory_id}"]

    memories_paths = {path for path in paths if path.startswith("/api/v1/memories")}
    assert memories_paths == {
        "/api/v1/memories",
        "/api/v1/memories/{memory_id}",
        "/api/v1/memories/recall",
        "/api/v1/memories/{memory_id}/supersede",
        "/api/v1/memories/{memory_id}/forget",
    }


def test_memory_recall_result_never_exposes_embedding_or_raw_distance() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    recall_item = schemas["MemoryRecallItem"]
    assert isinstance(recall_item, dict)
    properties = set(recall_item["properties"])
    assert properties == {"memory", "relevance", "is_current_truth"}

    recall_request = schemas["MemoryRecallRequest"]
    assert isinstance(recall_request, dict)
    assert set(recall_request["properties"]) == {
        "query",
        "memory_types",
        "scopes",
        "top_k",
        "as_of",
        "include_superseded",
        "min_relevance",
    }

    recall_response = schemas["MemoryRecallResult"]
    assert isinstance(recall_response, dict)
    assert set(recall_response["properties"]) == {"items"}


def test_memories_recall_does_not_accept_idempotency_key() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    operation = paths["/api/v1/memories/recall"]["post"]
    header_names = {p.get("name") for p in operation.get("parameters", [])}
    assert "Idempotency-Key" not in header_names


def test_memories_create_response_is_201_and_get_response_is_200() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    create_responses = paths["/api/v1/memories"]["post"]["responses"]
    assert "201" in create_responses
    get_responses = paths["/api/v1/memories/{memory_id}"]["get"]["responses"]
    assert "200" in get_responses
    assert "404" in get_responses


def test_memories_supersede_and_forget_responses_documented() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    supersede_responses = paths["/api/v1/memories/{memory_id}/supersede"]["post"]["responses"]
    assert "200" in supersede_responses
    assert "404" in supersede_responses
    assert "409" in supersede_responses
    assert "503" in supersede_responses

    forget_responses = paths["/api/v1/memories/{memory_id}/forget"]["post"]["responses"]
    assert "200" in forget_responses
    assert "404" in forget_responses


def test_memory_supersede_result_shape_never_exposes_embedding() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    supersede_result = schemas["MemorySupersedeResult"]
    assert isinstance(supersede_result, dict)
    assert set(supersede_result["properties"]) == {"old", "replacement"}

    supersede_request = schemas["MemorySupersedeRequest"]
    assert isinstance(supersede_request, dict)
    assert set(supersede_request["properties"]) == {
        "content",
        "confidence",
        "valid_from",
        "valid_until",
        "provenance",
    }
    assert "memory_type" not in supersede_request["properties"]
    assert "scope" not in supersede_request["properties"]


def test_memories_supersede_and_forget_accept_idempotency_key() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for path in (
        "/api/v1/memories/{memory_id}/supersede",
        "/api/v1/memories/{memory_id}/forget",
    ):
        operation = paths[path]["post"]
        header_names = {p.get("name") for p in operation.get("parameters", [])}
        assert "Idempotency-Key" in header_names


def test_memory_item_result_never_exposes_embedding() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    memory_item_result = schemas["MemoryItemResult"]
    assert isinstance(memory_item_result, dict)
    properties = set(memory_item_result["properties"])
    assert "embedding" not in properties
    assert properties == {
        "memory_id",
        "memory_type",
        "scope",
        "content",
        "lifecycle",
        "confidence",
        "valid_from",
        "valid_until",
        "created_at",
        "superseded_at",
        "superseded_by",
        "forgotten_at",
        "provenance",
    }

    memory_provenance_result = schemas["MemoryProvenanceResult"]
    assert isinstance(memory_provenance_result, dict)
    assert "embedding" not in memory_provenance_result["properties"]


EXPECTED_EPISODE_ROUTES = {
    "/api/v1/episodes": {"get", "post"},
    "/api/v1/episodes/{episode_id}": {"get"},
    "/api/v1/episodes/{episode_id}/invalidate": {"post"},
    "/api/v1/episodes/{episode_id}/forget": {"post"},
}
"""SM-CTX-001: exactly the five approved Episode operations (Contract v1
SS 75); no PATCH/PUT/DELETE (SS 22/76), no restore/supersede/unforget."""


def test_episode_routes_present_with_exact_methods() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    episode_paths = {path for path in paths if path.startswith("/api/v1/episodes")}
    assert episode_paths == set(EXPECTED_EPISODE_ROUTES)
    for path, methods in EXPECTED_EPISODE_ROUTES.items():
        assert set(paths[path]) == methods, path
        assert not {"patch", "put", "delete"} & set(paths[path])


def test_no_future_contextual_routes_or_contract_advertisement() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    # SM-CTX-002/003 checkpoint routes + the single SM-CTX-006 recall route.
    context_paths = {path for path in paths if path.startswith("/api/v1/context")}
    assert context_paths == {*EXPECTED_CHECKPOINT_ROUTES, CONTEXT_RECALL_PATH}
    for forbidden in (
        "/api/v1/episodes/{episode_id}/restore",
        "/api/v1/episodes/{episode_id}/supersede",
        "/api/v1/episodes/{episode_id}/unforget",
        "/api/v1/episodes/recall",
        "/api/v1/episodes/search",
        "/api/v1/context/checkpoints/{checkpoint_id}/restore",
        "/api/v1/context/checkpoints/{checkpoint_id}/unforget",
        "/api/v1/context/checkpoints/search",
        "/api/v1/context/explain",
        "/api/v1/context/history",
        "/api/v1/context/streams",
        "/api/v1/projects",
    ):
        assert forbidden not in paths
    assert "contextual_project_memory" not in json.dumps(schema)


CONTEXT_RECALL_PATH = "/api/v1/context/recall"
"""SM-CTX-006: the one Contextual Recall operation (POST only)."""


def test_context_recall_route_shape_follows_partial_contract() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    schemas = schema["components"]["schemas"]
    assert isinstance(paths, dict) and isinstance(schemas, dict)

    assert set(paths[CONTEXT_RECALL_PATH]) == {"post"}
    operation = paths[CONTEXT_RECALL_PATH]["post"]
    assert {"422", "503"} <= set(operation["responses"])
    assert not [
        path
        for path in paths
        if path.startswith("/api/v1/context/recall") and path != CONTEXT_RECALL_PATH
    ]

    request = schemas["ContextRecallRequest"]
    assert set(request["properties"]) == {
        "scope",
        "context_key",
        "intent",
        "query",
        "datasets",
        "include_evidence",
        "limits",
    }
    assert set(request["required"]) == {"scope", "intent", "query"}
    assert set(schemas["ContextRecallIntent"]["enum"]) == {
        "resume",
        "explain",
        "history",
        "context",
    }
    assert set(schemas["ContextRecallLimits"]["properties"]) == {
        "memories",
        "episodes",
        "historical_checkpoints",
        "knowledge",
        "evidence",
    }

    bundle = schemas["ProjectContextBundle"]
    assert set(bundle["properties"]) == {
        "scope",
        "context_key",
        "intent",
        "continuity_available",
        "current_checkpoint",
        "current_memories",
        "episodes",
        "historical_checkpoints",
        "knowledge_references",
        "evidence",
        "warnings",
        "degraded_sources",
    }
    assert "answer" not in bundle["properties"]
    assert "degraded" not in bundle["properties"]
    assert set(schemas["ContextRecallWarning"]["enum"]) == {
        "NO_CURRENT_CHECKPOINT",
        "PARTIAL_CONTEXT",
        "EVIDENCE_UNAVAILABLE",
        "AMBIGUOUS_CURRENT_TRUTH",
    }
    for name, result_class in (
        ("ContextRecallCheckpoint", "current_checkpoint"),
        ("ContextRecallMemory", "current_semantic"),
        ("ContextRecallEpisode", "historical_episode"),
        ("ContextRecallHistoricalCheckpoint", "historical_checkpoint"),
        ("ContextRecallEvidence", "evidence"),
    ):
        assert schemas[name]["properties"]["result_class"]["const"] == result_class, name
    assert "content" not in schemas["ContextRecallEvidence"]["properties"]
    assert "embedding" not in json.dumps(bundle)


def test_context_recall_evidence_owners_shape_follows_the_r2_amendment() -> None:
    schemas = openapi_schema()["components"]["schemas"]
    assert isinstance(schemas, dict)
    evidence = schemas["ContextRecallEvidence"]
    assert set(evidence["properties"]) == {
        "evidence_id",
        "source_type",
        "source_id",
        "availability",
        "result_class",
        "owners",
    }
    assert "owners" not in evidence.get("required", [])  # optional, additive
    owner = schemas["ContextRecallEvidenceOwner"]
    assert set(owner["properties"]) == {"owner_type", "owner_id", "support_mode"}
    assert set(owner["required"]) == {"owner_type", "owner_id", "support_mode"}
    assert set(owner["properties"]["owner_type"]["enum"]) == {"context_statement", "episode"}
    assert set(schemas["SupportMode"]["enum"]) == {"all_required", "any_sufficient"}
    # Per-resource support refs keep the SM-CTX-004 shape (no owners there).
    assert "owners" not in schemas["EvidenceResult"]["properties"]
    # No new top-level bundle field.
    assert "evidence_trace" not in schemas["ProjectContextBundle"]["properties"]


EXPECTED_CHECKPOINT_ROUTES = {
    "/api/v1/context/checkpoints": {"get", "post"},
    "/api/v1/context/checkpoints/current": {"get"},
    "/api/v1/context/checkpoints/{checkpoint_id}": {"get"},
    "/api/v1/context/checkpoints/{checkpoint_id}/supersede": {"post"},
    "/api/v1/context/checkpoints/{checkpoint_id}/invalidate": {"post"},
    "/api/v1/context/checkpoints/{checkpoint_id}/forget": {"post"},
}
"""SM-CTX-002 six operations + SM-CTX-003 supersede (handoff 11 SS 28/76/102);
no PATCH/PUT/DELETE, no Contextual Recall."""


def test_checkpoint_routes_present_with_exact_methods() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for path, methods in EXPECTED_CHECKPOINT_ROUTES.items():
        assert set(paths[path]) == methods, path
        assert not {"patch", "put", "delete"} & set(paths[path])
    assert paths["/api/v1/context/checkpoints"]["post"]["responses"].keys() >= {"201", "409"}
    supersede = paths["/api/v1/context/checkpoints/{checkpoint_id}/supersede"]["post"]
    assert supersede["responses"].keys() >= {"201", "404", "409", "422"}
    body_ref = supersede["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    assert body_ref.endswith("/ContextCheckpointSupersedeRequest")


def test_checkpoint_mutations_require_idempotency_key_and_reads_do_not_accept_it() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for path in (
        "/api/v1/context/checkpoints",
        "/api/v1/context/checkpoints/{checkpoint_id}/supersede",
        "/api/v1/context/checkpoints/{checkpoint_id}/invalidate",
        "/api/v1/context/checkpoints/{checkpoint_id}/forget",
    ):
        parameters = paths[path]["post"].get("parameters", [])
        header = next(p for p in parameters if p.get("name") == "Idempotency-Key")
        assert header["required"] is True
    for path in (
        "/api/v1/context/checkpoints",
        "/api/v1/context/checkpoints/current",
        "/api/v1/context/checkpoints/{checkpoint_id}",
    ):
        names = {p.get("name") for p in paths[path]["get"].get("parameters", [])}
        assert "Idempotency-Key" not in names


def test_checkpoint_schemas_separate_input_from_result_and_have_no_evidence() -> None:
    schema = openapi_schema()
    schemas = schema["components"]["schemas"]
    assert isinstance(schemas, dict)

    create = schemas["ContextCheckpointCreateRequest"]
    assert set(create["properties"]) == {
        "scope",
        "context_key",
        "objective",
        "current_state",
        "approved_decisions",
        "pending_work",
        "open_items",
        "blockers",
        "next_action",
        "provenance",
    }
    assert set(create["required"]) == {"scope", "current_state", "provenance"}
    assert set(schemas["ContextStatementCreateRequest"]["properties"]) == {"text", "support"}

    result = schemas["ContextCheckpointResult"]
    assert set(result["properties"]) == {
        "checkpoint_id",
        "scope",
        "context_key",
        "revision",
        "lifecycle",
        "objective",
        "current_state",
        "approved_decisions",
        "pending_work",
        "open_items",
        "blockers",
        "next_action",
        "provenance",
        "created_at",
        "superseded_at",
        "superseded_by",
        "invalidated_at",
        "forgotten_at",
    }
    current_state = json.dumps(result["properties"]["current_state"])
    assert "null" in current_state
    assert set(schemas["ContextStatementResult"]["properties"]) == {
        "statement_id",
        "text",
        "support",
    }
    rendered = json.dumps(
        {name: value for name, value in schemas.items() if name.startswith("ContextCheckpoint")}
        | {name: value for name, value in schemas.items() if name.startswith("ContextStatement")}
    ).lower()
    for forbidden in ("embedding", "support_mode", "invalidation_reason"):
        assert forbidden not in rendered


def test_episode_mutations_require_idempotency_key_and_reads_do_not_accept_it() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    assert isinstance(paths, dict)

    for path in (
        "/api/v1/episodes",
        "/api/v1/episodes/{episode_id}/invalidate",
        "/api/v1/episodes/{episode_id}/forget",
    ):
        parameters = paths[path]["post"].get("parameters", [])
        header = next(p for p in parameters if p.get("name") == "Idempotency-Key")
        assert header["required"] is True
    for path in ("/api/v1/episodes", "/api/v1/episodes/{episode_id}"):
        names = {p.get("name") for p in paths[path]["get"].get("parameters", [])}
        assert "Idempotency-Key" not in names


def test_episode_result_never_exposes_embedding_and_create_accepts_optional_support() -> None:
    schema = openapi_schema()
    components = schema["components"]
    assert isinstance(components, dict)
    schemas = components["schemas"]
    assert isinstance(schemas, dict)

    result = schemas["EpisodeResult"]
    assert "embedding" not in result["properties"]
    assert "invalidation_reason" not in result["properties"]
    assert "support" in result["properties"]
    create = schemas["EpisodeCreateRequest"]
    assert set(create["properties"]) == {
        "scope",
        "context_key",
        "kind",
        "summary",
        "situation",
        "reason",
        "outcome",
        "occurred_at",
        "confidence",
        "provenance",
        "support",
    }
    assert "support" not in create.get("required", [])


def test_evidence_support_shapes_follow_contract_and_no_evidence_api_exists() -> None:
    schema = openapi_schema()
    paths = schema["paths"]
    schemas = schema["components"]["schemas"]
    assert isinstance(paths, dict) and isinstance(schemas, dict)

    # SM-CTX-004: Evidence is declared by owners, never managed directly.
    assert not [path for path in paths if "evidence" in path.lower()]
    assert not [path for path in paths if path.startswith("/api/v1/context/statements")]

    support_request = schemas["SupportRequest"]
    assert set(support_request["properties"]) == {"mode", "refs"}
    assert set(support_request["required"]) == {"mode", "refs"}
    assert set(schemas["EvidenceRefRequest"]["properties"]) == {"source_type", "source_id"}
    support_result = schemas["SupportResult"]
    assert set(support_result["properties"]) == {"mode", "evidence"}
    assert set(schemas["EvidenceResult"]["properties"]) == {
        "evidence_id",
        "source_type",
        "source_id",
        "availability",
    }
    rendered = json.dumps(schemas)
    for source_type in ("session_entry", "memory_item", "episode", "source", "document", "chunk"):
        assert f'"{source_type}"' in rendered
    assert set(schemas["EvidenceSourceType"]["enum"]) == {
        "session_entry",
        "memory_item",
        "episode",
        "source",
        "document",
        "chunk",
    }
    assert set(schemas["SupportMode"]["enum"]) == {"all_required", "any_sufficient"}
    assert set(schemas["EvidenceAvailability"]["enum"]) == {"available", "unavailable", "forgotten"}
    assert "contextual_project_memory" not in rendered


def test_no_provider_or_database_configuration_schema_exposed() -> None:
    schema = openapi_schema()
    components = schema.get("components", {})
    assert isinstance(components, dict)
    component_schemas = components.get("schemas", {})
    assert isinstance(component_schemas, dict)
    forbidden_schema_name_fragments = (
        "DatabaseUrl",
        "Neo4jPassword",
        "LlmApiKey",
        "EmbeddingApiKey",
        "ProviderConfig",
        "Settings",
    )
    for name in component_schemas:
        assert not any(fragment in name for fragment in forbidden_schema_name_fragments), (
            f"provider/DB configuration schema leaked into OpenAPI: {name}"
        )
