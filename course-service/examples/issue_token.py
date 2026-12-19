"""Generate an expiring local lab token using JWT_SECRET from settings."""

import argparse
import time
from uuid import UUID

from src.core.config import get_settings
from src.web.security import token

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("admin", "professor", "student"))
    parser.add_argument("subject", type=UUID)
    args = parser.parse_args()
    secret = get_settings().jwt_secret
    if not secret:
        parser.error("Configure JWT_SECRET first")
    print(token(secret, args.subject, args.role, int(time.time()) + 3600))
