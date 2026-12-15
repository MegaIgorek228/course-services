"""One publisher pass. A broker adapter can be injected without coupling to Kafka."""

from datetime import UTC, datetime

from sqlalchemy import select, text

from src.db.models import Outbox


async def deliver(sessions, publish, batch=25):
    """Acknowledge after publish; consumers deduplicate by event ID."""
    delivered = 0
    for _ in range(batch):
        async with sessions.begin() as session:
            if session.bind.dialect.name == "sqlite":
                await session.execute(text("BEGIN IMMEDIATE"))
            row = await session.scalar(
                select(Outbox)
                .where(Outbox.published_at.is_(None))
                .order_by(Outbox.created_at, Outbox.id)
                .limit(1)
            )
            if row is None:
                break
            await publish(row.id, row.event, row.aggregate_id, row.payload)
            row.published_at = datetime.now(UTC).isoformat()
        delivered += 1
    return delivered
