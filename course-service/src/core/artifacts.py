"""Outbound ACL for the trusted artifact storage endpoint; never fetch user URLs."""

import asyncio
import time

import httpx

from src.core.ports import Problem


class ArtifactClient:
    def __init__(self, http, settings):
        self.http = http
        self.cfg = settings
        self.slots = asyncio.Semaphore(settings.http_parallel)
        self.failures = 0
        self.open_until = 0.0
        self.probing = False

    async def verify(self, submission_id):
        cfg = self.cfg
        if not cfg.artifacts_origin:
            raise Problem(503, "Artifact storage not configured")
        try:
            await asyncio.wait_for(self.slots.acquire(), cfg.http_timeout)
        except TimeoutError as exc:
            raise Problem(503, "Artifact storage busy") from exc
        probe = False
        try:
            if self.open_until:
                if time.monotonic() < self.open_until or self.probing:
                    raise Problem(503, "Artifact circuit open")
                probe = self.probing = True
            for n in range(cfg.http_retries + 1):
                try:
                    async with asyncio.timeout(cfg.http_timeout):
                        result = await self.http.get(
                            cfg.artifacts_origin,
                            params={"submission_id": str(submission_id)},
                        )
                    if result.status_code not in {408, 429, 500, 502, 503, 504}:
                        self.failures = 0
                        self.open_until = 0
                        if result.status_code == 404:
                            return False
                        if not result.is_success:
                            raise Problem(502, "Artifact storage rejected request")
                        return True
                except (httpx.TransportError, TimeoutError):
                    pass
                if n < cfg.http_retries:
                    await asyncio.sleep(cfg.http_backoff * 2**n)
            self.failures += 1
            if probe or self.failures >= cfg.http_threshold:
                self.open_until = time.monotonic() + cfg.http_cooldown
            raise Problem(503, "Artifact storage unavailable")
        finally:
            if probe:
                self.probing = False
            self.slots.release()
