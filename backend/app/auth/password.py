"""Password bcrypt hash / verify。"""
from __future__ import annotations

import logging

from passlib.context import CryptContext

logger = logging.getLogger("auth.password")

_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return _context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _context.verify(plain, hashed)
    except Exception:
        return False
