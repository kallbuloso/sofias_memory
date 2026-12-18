"""Session DELETE service and HTTP contract.

PostgreSQL cascades are integration-tested separately.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest

from sofias_memory.api.errors import SofiasMemoryError
from sofias_memory.api.middleware import API_KEY_HEADER
from sofias_memory.config import Settings
from sofias_memory.domain import SessionStatus
from sofias_memory.infrastructure.postgres.models import Session
from sofias_memory.schemas.common import ErrorCode
from sofias_memory.services.sessions import (
    SessionService,
    SessionUnitOfWork,
    UnitOfWorkFactory,
    session_delete_not_found_error,
)
from tests.unit._app_factory import create_app

API_KEY = "sf-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
STAMP = datetime(2026, 1, 1, tzinfo=UTC)


class Store:
    def __init__(self, session: Session) -> None:
        self.session: Session | None = session
        self.query_ids: list[UUID] = [session.id]
        self.calls: list[str] = []
        self.commits = 0


class Sessions:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def get_by_id_for_update(self, session_id: UUID) -> Session | None:
        self.store.calls.append("lock")
        row = self.store.session
        return row if row and row.id == session_id else None

    async def delete(self, session: Session) -> None:
        assert self.store.session is session
        self.store.calls.append("delete")
        self.store.session = None


class Queries:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def clear_session_context(self, session_id: UUID) -> None:
        assert self.store.session and self.store.session.id == session_id
        self.store.calls.append("clear")
        self.store.query_ids = []


class UnitOfWork:
    def __init__(self, store: Store) -> None:
        self.sessions = Sessions(store)
        self.queries = Queries(store)
        self.store = store

    async def __aenter__(self) -> UnitOfWork:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def commit(self) -> None:
        self.store.calls.append("commit")
        self.store.commits += 1


def make_service(store: Store) -> SessionService:
    def new_uow() -> SessionUnitOfWork:
        return cast(SessionUnitOfWork, UnitOfWork(store))

    return SessionService(unit_of_work_factory=cast(UnitOfWorkFactory, new_uow))


@pytest.mark.parametrize("status", [SessionStatus.ACTIVE, SessionStatus.ARCHIVED])
@pytest.mark.asyncio
async def test_delete_clears_context_before_deleting_and_commits_once(
    status: SessionStatus,
) -> None:
    session = Session(
        id=uuid4(),
        key=f"delete-{uuid4().hex}",
        name=None,
        status=status,
        metadata_={},
        created_at=STAMP,
        updated_at=STAMP,
        archived_at=STAMP if status == SessionStatus.ARCHIVED else None,
    )
    store = Store(session)
    service = make_service(store)

    assert await service.delete_session(session.id) is None
    assert store.session is None
    assert store.query_ids == []
    assert store.calls == ["lock", "clear", "delete", "commit"]
    assert store.commits == 1

    with pytest.raises(SofiasMemoryError) as exc:
        await service.delete_session(session.id)
    assert exc.value.status_code == 404
    assert exc.value.code == ErrorCode.SESSION_NOT_FOUND
    assert store.commits == 1


@pytest.mark.asyncio
async def test_delete_missing_session_is_404_and_does_not_mutate() -> None:
    session = Session(
        id=uuid4(),
        key="different",
        name=None,
        status=SessionStatus.ACTIVE,
        metadata_={},
        created_at=STAMP,
        updated_at=STAMP,
        archived_at=None,
    )
    store = Store(session)
    with pytest.raises(SofiasMemoryError) as exc:
        await make_service(store).delete_session(uuid4())
    assert exc.value.status_code == 404
    assert exc.value.code == ErrorCode.SESSION_NOT_FOUND
    assert store.calls == ["lock"]
    assert store.session is session


@pytest.mark.asyncio
async def test_delete_http_204_404_and_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session_uuid = uuid4()
    deleted = False

    class FakeService:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def delete_session(self, candidate: UUID) -> None:
            nonlocal deleted
            assert candidate == session_uuid
            if deleted:
                raise session_delete_not_found_error(candidate)
            deleted = True

    monkeypatch.setattr("sofias_memory.api.routes.sessions.SessionService", FakeService)
    app = create_app(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            api_key=API_KEY,
            database_url="postgresql+asyncpg://sf:fake@postgres:5432/sf",
            neo4j_password="fake-neo4j",
            llm_api_key="sk-fake",
            cognitive_idempotency_hmac_key=(
                "test-cognitive-idempotency-hmac-key-0123456789abcdef"
            ),
            app_env="test",
            data_directory=tmp_path,
        ),
        enable_postgres_readiness=False,
        enable_neo4j=False,
    )
    url = f"/api/v1/sessions/{session_uuid}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        denied = await client.delete(url)
        success = await client.delete(url, headers={API_KEY_HEADER: API_KEY})
        repeated = await client.delete(url, headers={API_KEY_HEADER: API_KEY})

    assert denied.status_code == 401
    assert deleted is True
    assert success.status_code == 204
    assert success.content == b""
    assert repeated.status_code == 404
    assert repeated.json()["error"]["code"] == "SESSION_NOT_FOUND"
