"""Query audit persistence."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sofias_memory.infrastructure.postgres.models import Query


class QueryRepository:
    """Persist recall audit records without exposing SQLAlchemy from services."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, query: Query) -> Query:
        self._session.add(query)
        await self._session.flush()
        return query

    async def clear_session_context(self, session_id: UUID) -> None:
        """Remove denormalized entry ids before deleting their owning Session.

        The Session FK itself is SET NULL by PostgreSQL upon deletion.
        Query audit, answers and knowledge provenance remain independent.
        """
        await self._session.execute(
            update(Query)
            .where(Query.session_id == session_id)
            .values(session_context_entry_ids=[])
        )

    async def get_by_id(self, query_id: UUID) -> Query | None:
        result = await self._session.scalar(select(Query).where(Query.id == query_id))
        return cast(Query | None, result)

    async def list_by_session(
        self,
        session_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Query]:
        """Deterministic ``(created_at, id)`` ordering, oldest-first, for
        ``GET /api/v1/sessions/{session_uuid}/queries`` (SM-603)."""

        statement = (
            select(Query)
            .where(Query.session_id == session_id)
            .order_by(Query.created_at.asc(), Query.id.asc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.scalars(statement)
        return list(result)

    async def count_by_session(self, session_id: UUID) -> int:
        statement = select(func.count()).select_from(Query).where(Query.session_id == session_id)
        result = await self._session.scalar(statement)
        return int(result or 0)
