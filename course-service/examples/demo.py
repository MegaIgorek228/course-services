"""Run from course-service with uv run python -m examples.demo."""

import os
import secrets
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
from tests.test_live_http import exercise

ROOT = Path(__file__).resolve().parents[2]


def main():
    env = dict(
        os.environ,
        JWT_SECRET=secrets.token_hex(32),
        WEBHOOK_SECRET=secrets.token_hex(32),
        CACHE_ENABLED="true",
    )
    port = env.get("COURSE_PORT", "8000")

    def compose(*args, capture=False):
        result = subprocess.run(
            ["docker", "compose", "-p", "courses-lab08", *args],
            cwd=ROOT,
            env=env,
            check=True,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        )
        return result.stdout.strip() if capture else None

    compose("pull", "redis", "--policy", "missing")
    compose("build", "course-service")
    compose(
        "up",
        "--detach",
        "--wait",
        "--pull",
        "never",
        "course-service",
        "worker",
        "beat",
    )
    uid = compose("exec", "-T", "course-service", "id", "-u", capture=True)
    assert uid == "10001", uid
    print("Non-root UID:", uid)
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, trust_env=False, timeout=10) as client:
        cid = exercise(
            client,
            str(uuid4()),
            env["JWT_SECRET"],
            env["WEBHOOK_SECRET"],
            verify_cache=True,
        )
    print("16 HTTP operations + signed webhook + cache MISS / HIT / eviction: OK")
    # Match this specific course, even if the demo volume has older events.
    check = """import json,sys
from redis import Redis
r=Redis(host='redis')
for data in r.hvals('course:inbox'):
    if json.loads(data)=={'event':'course.deleted','aggregate_id':sys.argv[1]}:
        print('delivered')
        break
"""
    for _ in range(30):
        if (
            compose("exec", "-T", "worker", "python", "-c", check, cid, capture=True)
            == "delivered"
        ):
            print("Beat -> Celery worker -> Redis inbox: course.deleted OK")
            print(url + "/docs")
            return
        time.sleep(1)
    raise RuntimeError("Outbox delivery timed out")


if __name__ == "__main__":
    main()
