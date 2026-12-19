"""Run a short cache demo inside the already running API container."""

import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
from src.web.security import token


def show():
    subject = uuid4()
    jwt = token(os.environ["JWT_SECRET"], subject, "admin", int(time.time()) + 60)
    headers = {"Authorization": f"Bearer {jwt}", "Idempotency-Key": str(uuid4())}
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as c:
        data = {
            "title": "Cache demo",
            "description": "Практический курс программирования на Python",
            "teacher_id": str(subject),
        }
        created = c.post("/api/v1/courses", headers=headers, json=data)
        created.raise_for_status()
        path = "/api/v1/courses/" + created.json()["id"]
        print("POST", path, created.status_code)

        def read(status, cache):
            response = c.get(path)
            response.raise_for_status()
            actual = response.json()["status"], response.headers["X-Cache"]
            print("GET", response.status_code, *actual)
            assert actual == (status, cache)

        try:
            read("DRAFT", "MISS")
            read("DRAFT", "HIT")
            result = c.patch(path, headers=headers, json={"status": "ACTIVE"})
            result.raise_for_status()
            print("PATCH", result.status_code, "ACTIVE")
            read("ACTIVE", "MISS")
        finally:
            deleted = c.delete(path, headers=headers)
            deleted.raise_for_status()
            print("DELETE", deleted.status_code)


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        show()
    else:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "courses-lab08-course-service-1",
                "python",
                "-",
                "--inside",
            ],
            input=Path(__file__).read_bytes(),
            check=True,
        )
