"""Interactive Swagger helper for an already running local Compose stack."""

import subprocess
import webbrowser
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

API = "courses-lab08-course-service-1"
URL = "http://127.0.0.1:8000"
ROLES = {"1": "admin", "2": "professor", "3": "student"}


def copy(value):
    subprocess.run(["clip.exe"], input=value.encode("ascii"), check=True)


def issue(role, subject):
    script = Path(__file__).with_name("issue_token.py")
    result = subprocess.run(
        ["docker", "exec", "-i", API, "python", "-", role, subject],
        input=script.read_bytes(),
        capture_output=True,
        timeout=20,
        check=True,
    )
    token = result.stdout.decode("ascii").strip()
    if token.count(".") != 2 or any(c.isspace() for c in token):
        raise ValueError("Invalid token")
    return token


def main():
    try:
        with urlopen(URL + "/service", timeout=5) as response:
            if response.status != 200:
                raise OSError
    except OSError:
        input("Сначала запусти Start.cmd. Enter — выход.")
        return

    ids = {role: str(uuid4()) for role in ROLES.values()}
    print("Токены действуют один час")
    while True:
        print("\n1 - admin     2 - professor     3 - student")
        print("4 - новый Idempotency-Key      5 - teacher_id преподавателя")
        print("6 - открыть Swagger             0 - выход")
        choice = input("Выбери номер и нажми Enter > ").strip()
        try:
            if choice == "0":
                return
            if choice in ROLES:
                role = ROLES[choice]
                copy(issue(role, ids[role]))
                print(f"Токен {role} скопирован")
            elif choice in ("4", "5"):
                value = str(uuid4()) if choice == "4" else ids["professor"]
                copy(value)
                print("UUID скопирован:", value)
            elif choice == "6":
                webbrowser.open(URL + "/docs")
            else:
                print("Такой команды нет. Выбери пункт от 0 до 6.")
        except (OSError, ValueError, subprocess.SubprocessError):
            print("Не удалось скопировать значение. Проверь Docker и буфер обмена.")


if __name__ == "__main__":
    main()
