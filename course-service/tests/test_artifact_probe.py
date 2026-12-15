import asyncio
from uuid import uuid4

import httpx
from src.core.artifact_probe import ArtifactProbe
from src.core.config import Settings


def test_artifact_probe_parallel_limit_and_timeout():
    async def experiment(parallel):
        active = 0
        peak = 0

        async def service(request):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            try:
                await asyncio.sleep(0.01)
                return httpx.Response(200, request=request)
            finally:
                active -= 1

        probe = ArtifactProbe(
            Settings(
                artifact_probe_origin="https://artifact.test/status",
                artifact_probe_parallel=parallel,
                artifact_probe_timeout=0.5,
            ),
            httpx.MockTransport(service),
        )
        loop = asyncio.get_running_loop()
        start = loop.time()
        assert all(await asyncio.gather(*(probe.verify(uuid4()) for _ in range(6))))
        return peak, loop.time() - start

    async def timeout():
        async def service(request):
            await asyncio.sleep(0.5)
            return httpx.Response(200, request=request)

        probe = ArtifactProbe(
            Settings(
                artifact_probe_origin="https://artifact.test/status",
                artifact_probe_timeout=0.02,
            ),
            httpx.MockTransport(service),
        )
        assert not await probe.verify(uuid4())

    serial_peak, serial_delay = asyncio.run(experiment(1))
    parallel_peak, parallel_delay = asyncio.run(experiment(2))
    print(f"6 requests: serial {serial_delay:.3f}s; parallel {parallel_delay:.3f}s")
    assert (serial_peak, parallel_peak) == (1, 2)
    asyncio.run(timeout())
