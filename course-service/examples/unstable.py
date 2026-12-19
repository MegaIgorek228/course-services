"""Lecture fault server, for loopback tests only. Never run inside course-service."""

import asyncio
import os
import random
import signal
import sys
import time

from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse

app = FastAPI()


async def unstable_stream(delay):
    yield b"1" * 1000
    yield b"2" * 1000
    await asyncio.sleep(delay)
    raise ConnectionResetError


@app.get("/")
async def fault(
    status_code: int = 200,
    delay: float = 0,
    bet_on_fail: float = 0,
    broken_content: bool = False,
    broken_stream: bool = False,
    shutdown: bool = False,
):
    if delay:
        time.sleep(delay)
    if bet_on_fail and random.random() < bet_on_fail:
        sys.exit(1)
    if broken_content:
        return Response(status_code=status_code, headers={"Content-Length": "1"})
    if broken_stream:
        return StreamingResponse(unstable_stream(delay))
    if shutdown:
        await asyncio.sleep(delay)
        os.kill(os.getpid(), signal.SIGTERM)
    return Response(status_code=status_code)
