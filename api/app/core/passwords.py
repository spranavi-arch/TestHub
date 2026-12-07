"""Password rules (5A): at least 10 characters, not a common password, not your email name.

The common list (app/data/common_passwords.txt) is bundled, so no outside service is asked.
Existing passwords keep working; the rules apply whenever a password is set.
"""

import re
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, status

MIN_LENGTH = 10
MAX_LENGTH = 200
_LIST = Path(__file__).resolve().parent.parent / "data" / "common_passwords.txt"


@lru_cache(maxsize=1)
def _common() -> frozenset[str]:
    with _LIST.open(encoding="utf-8") as fh:
        return frozenset(line.strip() for line in fh if line.strip() and not line.startswith("#"))


def password_problem(password: str) -> str | None:
    """The reason a new password is refused, or None."""
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters"
    if len(password) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters"
    if password.strip().lower() in _common():
        return "This password is too common. Choose one that's harder to guess"
    return None


def check_password_for(password: str, email: str) -> None:
    """Routes that know the person's email also refuse passwords built from it."""
    name = email.split("@", 1)[0].lower()
    parts = [p for p in re.split(r"[^a-z0-9]+", name) if len(p) >= 4] + ([name] if len(name) >= 4 else [])
    low = password.lower()
    if any(p in low for p in parts):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Don't use your email name in your password")
