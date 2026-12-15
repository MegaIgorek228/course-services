"""Optional HTTP artifact-presence probe for the API lab."""

import asyncio

import httpx

from src.core.config import Settings


class ArtifactProbe:
    def __init__(self, cfg: Settings, transport=None):
        self.origin = cfg.artifact_probe_origin.rstrip("/")
        self.timeout = cfg.artifact_probe_timeout
        self.slots = asyncio.Semaphore(cfg.artifact_probe_parallel)
        self.transport = transport

    async def verify(self, submission_id):
        if not self.origin:
            return False
        async with self.slots:
            try:
                async with asyncio.timeout(self.timeout):
                    async with httpx.AsyncClient(
                        timeout=self.timeout, transport=self.transport
                    ) as client:
                        result = await client.get(f"{self.origin}/{submission_id}")
                        return result.is_success
            except (TimeoutError, httpx.RequestError):
                return False
