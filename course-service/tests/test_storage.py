from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import selectinload
from src.db import models as m
from src.db.store import SqlUnitOfWork, database


@pytest.mark.asyncio
@pytest.mark.integration
async def test_query_count_and_rollback(tmp_path):
    engine, sessions = database(f"sqlite+aiosqlite:///{tmp_path / 'store.db'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(m.Base.metadata.create_all)
        async with SqlUnitOfWork(sessions, True) as uow:
            for i in range(4):
                cid = str(uuid4())
                await uow.repo.save(
                    "course",
                    id=cid,
                    title=f"Course {i}",
                    teacher_id=str(uuid4()),
                    status="ACTIVE",
                    created_at="2026-01-01",
                    updated_at="2026-01-01",
                )
                await uow.repo.save(
                    "assignment",
                    id=str(uuid4()),
                    course_id=cid,
                    title="Lab",
                    attempts_limit=3,
                    date_start="2026-01-01",
                    date_end="2026-02-01",
                    created_at="2026-01-01",
                    updated_at="2026-01-01",
                )
        count = 0

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def counter(conn, cursor, statement, params, context, many):
            nonlocal count
            if statement.lstrip().upper().startswith("SELECT"):
                count += 1

        async with sessions() as session:
            courses = list(await session.scalars(select(m.Course)))
            naive = [
                list(
                    await session.scalars(
                        select(m.Assignment).where(m.Assignment.course_id == c.id)
                    )
                )
                for c in courses
            ]
        assert count == 5
        count = 0
        async with sessions() as session:
            courses = list(
                await session.scalars(
                    select(m.Course).options(selectinload(m.Course.assignments))
                )
            )
            assert sum(map(len, naive)) == sum(len(c.assignments) for c in courses) == 4
        assert count == 2
        with pytest.raises(RuntimeError):
            async with SqlUnitOfWork(sessions, True) as uow:
                await uow.repo.delete(await uow.repo.get("course", cid))
                await uow.repo.save(
                    "outbox",
                    id=str(uuid4()),
                    event="test",
                    aggregate_id=cid,
                    payload={},
                    created_at="now",
                )
                raise RuntimeError("abort")
        async with sessions() as session:
            assert await session.get(m.Course, cid)
            assert not list(await session.scalars(select(m.Outbox)))
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_outbox_retries_unacknowledged_event(tmp_path):
    from unittest.mock import AsyncMock

    from src.db.outbox import deliver

    engine, sessions = database(f"sqlite+aiosqlite:///{tmp_path / 'events.db'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(m.Base.metadata.create_all)
        async with SqlUnitOfWork(sessions, True) as uow:
            await uow.repo.save(
                "outbox",
                id="event",
                event="sample",
                aggregate_id="id",
                payload={"a": 1},
                created_at="now",
            )
        with pytest.raises(OSError):
            await deliver(sessions, AsyncMock(side_effect=OSError()))
        sink = AsyncMock()
        assert await deliver(sessions, sink) == 1
        assert await deliver(sessions, sink) == 0
        sink.assert_awaited_once_with("event", "sample", "id", {"a": 1})
    finally:
        await engine.dispose()
