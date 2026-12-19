"""Exercise the role dependency directly without a server or database."""

import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from src.core.ports import Problem
from src.web.security import require, token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,expected",
    [
        ("missing", 401),
        ("expired", 401),
        ("tampered", 401),
        ("student", 403),
        ("admin", 200),
        ("invalid-role", 401),
        ("disabled", 503),
    ],
)
@pytest.mark.unit
async def test_admin_guard(case, expected):
    admin = require("admin")
    secret = uuid4().hex
    user = uuid4()
    cfg = SimpleNamespace(jwt_secret="" if case == "disabled" else secret)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=cfg)))
    role = {"student": "student", "invalid-role": []}.get(case, "admin")
    expires = int(time.time()) + (-60 if case == "expired" else 60)
    jwt = token(secret, user, role, expires)
    if case == "tampered":
        jwt += "x"
    cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=jwt)
    if expected == 200:
        assert await admin(req, cred) == (str(user), "admin")
    else:
        with pytest.raises(Problem) as error:
            await admin(req, None if case == "missing" else cred)
        assert error.value.status == expected
