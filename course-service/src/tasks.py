"""Deliver pending outbox notifications to an idempotent Redis inbox."""

import asyncio
import json

from celery import Celery
from redis.exceptions import ConnectionError, TimeoutError
from sqlalchemy.exc import OperationalError

from src.core.cache import connect
from src.core.config import get_settings
from src.db.outbox import deliver
from src.db.store import database

app = Celery("courses", broker=get_settings().broker_url)
app.conf.update(
    task_ignore_result=True,
    beat_schedule={"outbox": {"task": "courses.publish", "schedule": 10.0}},
)


async def publish_batch(cfg):
    inbox = connect(cfg.redis_url)
    if inbox is None:
        raise ValueError("REDIS_URL is required for delivery")
    engine, sessions = database(cfg.database_url)

    async def publish(event_id, event, aggregate_id, payload):
        # The hash field is both the notification and its deduplication key.
        message = json.dumps({"event": event, "aggregate_id": aggregate_id})
        await inbox.hsetnx("course:inbox", event_id, message)

    try:
        return await deliver(sessions, publish, batch=25)
    finally:
        await engine.dispose()
        await inbox.aclose()


@app.task(
    name="courses.publish",
    acks_late=True,
    autoretry_for=(ConnectionError, TimeoutError, OperationalError),
    retry_backoff=True,
    retry_backoff_max=8,
    retry_jitter=False,
    max_retries=3,
)
def publish_outbox():
    return asyncio.run(publish_batch(get_settings()))
