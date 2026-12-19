"""Live course-to-grade walkthrough on the running courses-lab08 stack."""

import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from src.web.security import token


def walkthrough(client):
    users = {role: uuid4() for role in ("admin", "professor", "student")}
    expires = int(time.time()) + 600
    tokens = {
        role: token(os.environ["JWT_SECRET"], uid, role, expires)
        for role, uid in users.items()
    }

    def send(role, method, path, body=None, key=None):
        headers = {"Authorization": "Bearer " + tokens[role]}
        if key:
            headers["Idempotency-Key"] = str(key)
        response = client.request(method, path, headers=headers, json=body)
        response.raise_for_status()
        print(f"{role:<10} {method:<6} {response.status_code}", end="  ")
        return response

    def show_course(path):
        response = send("student", "GET", path)
        status = response.json()["status"]
        cache = response.headers["X-Cache"]
        print(f"Курс {status}   {cache}")

    course = send(
        "admin",
        "POST",
        "courses",
        {
            "title": "Основы Python",
            "description": "Практический курс программирования на Python",
            "teacher_id": str(users["professor"]),
        },
        uuid4(),
    ).json()
    path = "courses/" + course["id"]
    print("Курс", course["title"])
    try:
        show_course(path)
        show_course(path)
        send("professor", "PATCH", path, {"status": "ACTIVE"})
        print("Курс активирован")
        show_course(path)
        today = datetime.now(UTC).date()
        task = send(
            "professor",
            "POST",
            "assignments",
            {
                "course_id": course["id"],
                "title": "Сортировка массива",
                "attempts_limit": 3,
                "date_start": str(today),
                "date_end": str(today + timedelta(days=14)),
            },
            uuid4(),
        ).json()
        print(f"{task['title']} · попыток {task['attempts_limit']}")
        body = {
            "assignment_id": task["id"],
            "repository_url": "https://example.org/student/lab",
        }
        key = uuid4()
        submission = send("student", "POST", "submissions", body, key).json()
        sid = submission["id"]
        print(f"{submission['status']}  ID {sid}")
        replay = send("student", "POST", "submissions", body, key).json()
        assert replay["id"] == sid
        print("Повтор с тем же ключом, ID", replay["id"])
        review = f"submissions/{sid}/review"
        send(
            "professor",
            "POST",
            review,
            {
                "type": "MANUAL",
                "status": "PASSED",
                "mark": 9,
                "feedback": "Работа зачтена",
            },
            uuid4(),
        )
        print("Оценка выставлена")
        result = send("student", "GET", review).json()
        assert result["mark"] == 9
        print(f"{result['mark']:g}/10 · {result['feedback']}")
        if "--pause" in sys.argv:
            base = f"http://127.0.0.1:{sys.argv[-1]}/api/v1/"
            print("Курс     ", base + path)
            print("Задание  ", base + "assignments/" + task["id"])
            print("Сдача    ", base + "submissions/" + sid)
            input("Enter — удалить демонстрационный курс и его задания ")
    finally:
        send("admin", "DELETE", path)
        print("Демонстрационный курс удалён.")


if __name__ == "__main__":
    if "--inside" in sys.argv:
        with httpx.Client(
            base_url="http://127.0.0.1:8000/api/v1/", trust_env=False
        ) as api:
            walkthrough(api)
    else:
        pause = "--pause" in sys.argv
        command = ["docker", "exec"]
        if pause:
            command.append("-i")
        command.extend(
            [
                "courses-lab08-course-service-1",
                "python",
                "-c",
                Path(__file__).read_text(encoding="utf-8"),
                "--inside",
            ]
        )
        if pause:
            command.extend(["--pause", os.getenv("COURSE_PORT", "8000")])
        subprocess.run(command, check=True)
