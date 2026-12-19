"""Redis cache-aside for public course cards and an IP request counter."""

import json
import logging

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError, WatchError

from src.core.ports import Problem

log = logging.getLogger(__name__)
# Both operations run atomically: a crash cannot leave a permanent counter.
COUNT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


def connect(url):
    if not url:
        return None
    return Redis.from_url(
        url, socket_timeout=1, socket_connect_timeout=1, retry=Retry(NoBackoff(), 0)
    )


async def check_rate(client, ip, cfg):
    if client is None or not cfg.rate_limit:
        return
    try:
        count = await client.eval(COUNT, 1, f"course:rate:{ip}", cfg.rate_window)
    except RedisError:
        log.warning("Redis unavailable, rate limiting skipped")
        return
    if count > cfg.rate_limit:
        raise Problem(429, "Too many course requests")


def key(course_id):
    return f"course:card:{course_id}"


async def read_card(client, course_id, cfg, load):
    if client is None or not cfg.cache_enabled:
        return await load(), "BYPASS"
    name = key(course_id)
    value = None
    try:
        async with client.pipeline() as pipe:
            await pipe.watch(name)
            raw = await pipe.get(name)
            if raw is not None:
                return json.loads(raw), "HIT"
            value = await load()
            pipe.multi()
            pipe.set(name, json.dumps(value), ex=cfg.cache_ttl)
            await pipe.execute()
            return value, "MISS"
    except WatchError:
        # A writer or another reader changed the card during the SQL read.
        return value if value is not None else await load(), "MISS"
    except RedisError:
        log.warning("Redis unavailable, using SQLite")
        return value if value is not None else await load(), "BYPASS"


async def invalidate(client, course_id):
    if client is not None:
        try:
            # SET then DEL also invalidates WATCH on a previously absent key.
            async with client.pipeline() as pipe:
                pipe.set(key(course_id), b"", ex=1)
                pipe.delete(key(course_id))
                await pipe.execute()
        except RedisError:
            log.warning("Cache invalidation failed, stale data bounded by TTL")
