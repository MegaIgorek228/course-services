import asyncio
import socket
import subprocess
import sys
import time

import httpx
import pytest
from src.core.artifacts import ArtifactClient
from src.core.config import Settings
from src.core.ports import Problem


@pytest.fixture
def upstream():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "examples.unstable:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(trust_env=False, timeout=0.2) as client:
            for _ in range(150):
                if proc.poll() is not None:
                    pytest.fail("fault server exited during startup")
                try:
                    if client.get(url).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.025)
            else:
                pytest.fail("fault server startup timeout")
        yield url
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)


@pytest.mark.asyncio
@pytest.mark.integration
async def test_real_fault_server(upstream):
    cfg = Settings(
        artifacts_origin=upstream, http_timeout=0.15, http_retries=0, http_threshold=10
    )
    async with httpx.AsyncClient(trust_env=False) as http:
        cases: list[tuple[dict[str, str | int | float], bool | int]] = [
            ({}, True),
            ({"status_code": 404}, False),
            ({"status_code": 400}, 502),
            ({"status_code": 503}, 503),
            ({"broken_content": "true"}, 503),
            ({"broken_stream": "true"}, 503),
            ({"delay": 0.4}, 503),
        ]
        for query, expected in cases:
            # Keep fault parameters alongside the requested submission ID.
            http.params = query
            adapter = ArtifactClient(http, cfg)
            if type(expected) is bool:
                assert await adapter.verify("demo") is expected
            else:
                with pytest.raises(Problem) as e:
                    await adapter.verify("demo")
                assert e.value.status == expected


@pytest.mark.asyncio
@pytest.mark.unit
async def test_retry_circuit_half_open_and_bulkhead():
    calls, active, peak = 0, 0, 0
    status, pause = 503, 0.0

    async def upstream(request):
        nonlocal calls, active, peak
        calls += 1
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(pause)
            return httpx.Response(status)
        finally:
            active -= 1

    cfg = Settings(
        artifacts_origin="http://storage.test/",
        http_timeout=0.5,
        http_parallel=2,
        http_retries=1,
        http_backoff=0,
        http_threshold=1,
        http_cooldown=0.02,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        acl = ArtifactClient(client, cfg)
        for _ in range(2):
            with pytest.raises(Problem):
                await acl.verify("id")
        assert calls == 2  # two attempts of the first call; second call short-circuited
        await asyncio.sleep(0.03)
        status, pause = 200, 0.015
        assert await acl.verify("id")
        assert all(await asyncio.gather(*(acl.verify(str(i)) for i in range(6))))
        assert peak == 2
