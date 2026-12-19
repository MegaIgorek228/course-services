from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.sql.functions import count

from src.core.ports import Problem
from src.db import models as m

PAGED: dict[str, type[m.Course] | type[m.Assignment]] = {
    "course": m.Course,
    "assignment": m.Assignment,
}
TABLES: dict[str, type[m.Entity]] = {
    **PAGED,
    "submission": m.Submission,
    "review": m.Review,
    "outbox": m.Outbox,
    "receipt": m.Receipt,
}


def database(url):
    engine = create_async_engine(url)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=10000")

    return engine, async_sessionmaker(engine, expire_on_commit=False)


class SqlRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, kind, id):
        model = TABLES[kind]
        field = m.Review.submission_id if kind == "review" else model.id
        return await self.session.scalar(select(model).where(field == str(id)))

    async def page(self, kind, offset, limit):
        model: type[m.Course] | type[m.Assignment] = PAGED[kind]
        total = await self.session.scalar(select(count()).select_from(model))
        rows = await self.session.scalars(
            select(model)
            .order_by(model.created_at, model.id)
            .offset(offset)
            .limit(limit)
        )
        return list(rows), total

    async def count_attempts(self, assignment, student):
        return await self.session.scalar(
            select(count())
            .select_from(m.Submission)
            .where(
                m.Submission.assignment_id == assignment,
                m.Submission.student_id == student,
            )
        )

    async def receipt(self, scope, key):
        return await self.session.scalar(
            select(m.Receipt).where(m.Receipt.scope == scope, m.Receipt.key == key)
        )

    async def save(self, kind, **values):
        obj = TABLES[kind](**values)
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def delete(self, obj):
        await self.session.delete(obj)


class SqlUnitOfWork:
    def __init__(self, sessions, write=False):
        self.session = sessions()
        self.write = write
        self.repo = SqlRepository(self.session)

    async def __aenter__(self):
        try:
            if self.write and self.session.bind.dialect.name == "sqlite":
                # Acquire the writer slot before reading counters and receipts.
                await self.session.execute(text("BEGIN IMMEDIATE"))
            return self
        except BaseException:
            await self.session.close()
            raise

    async def __aexit__(self, typ, exc, tb):
        try:
            if typ:
                await self.session.rollback()
                if isinstance(exc, IntegrityError):
                    raise Problem(409, "Conflicting change") from exc
            else:
                try:
                    await self.session.commit()
                except IntegrityError as error:
                    await self.session.rollback()
                    raise Problem(409, "Conflicting change") from error
        finally:
            await self.session.close()
