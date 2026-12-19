import base64
import hashlib
import hmac
import json
import time
from typing import Annotated, NamedTuple
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core.ports import Problem

bearer = HTTPBearer(auto_error=False)


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token(secret, subject, role, expires):
    """Issue a local lab JWT. Production identity belongs to Keycloak."""
    header = encode(b'{"alg":"HS256","typ":"JWT"}')
    payload = encode(
        json.dumps({"sub": str(subject), "role": role, "exp": expires}).encode()
    )
    signed = f"{header}.{payload}"
    return (
        signed + "." + encode(hmac.digest(secret.encode(), signed.encode(), "sha256"))
    )


def decode(part):
    return json.loads(
        base64.b64decode(part + "=" * (-len(part) % 4), altchars=b"-_", validate=True)
    )


class Actor(NamedTuple):
    id: str
    role: str


def require(*roles):
    async def auth(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ):
        if not credentials:
            raise Problem(401, "Bearer token required")
        secret = request.app.state.settings.jwt_secret
        if not secret:
            raise Problem(503, "Token verification not configured")
        try:
            header, payload, signature = credentials.credentials.split(".")
            expected = encode(
                hmac.digest(
                    secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256
                )
            )
            if (
                not hmac.compare_digest(expected, signature)
                or decode(header)["alg"] != "HS256"
            ):
                raise ValueError
            claims = decode(payload)
            if type(claims["exp"]) is not int or claims["exp"] <= time.time():
                raise ValueError
            subject = str(UUID(claims["sub"]))
            role = claims["role"]
            if not isinstance(role, str):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise Problem(401, "Invalid or expired token") from exc
        if role not in roles:
            raise Problem(403, "Role not allowed")
        return Actor(subject, role)

    return auth
