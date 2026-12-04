"""Helpers for the list search boxes: literal LIKE patterns, HTML-free text, and keys in this project."""

from sqlalchemy import func
from sqlalchemy.sql.elements import ColumnElement


def like(term: str) -> str:
    """ILIKE pattern for the literal text: % and _ match themselves (Postgres escapes with a backslash)."""
    escaped = term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


def html_text(column) -> ColumnElement:
    """The column with HTML tags removed, so searching "strong" doesn't match <strong>."""
    return func.regexp_replace(column, "<[^>]+>", " ", "g")


def key_number(term: str, project_key: str, letter: str = "") -> int | None:
    """The number in a key typed in this project's search: "MM-I3", "I3" or "3" -> 3 for issues (letter "I").
    A key from another project ("PP-3" while searching MM) matches nothing."""
    prefix, dash, rest = term.strip().rpartition("-")
    if dash and prefix and prefix.upper() != project_key.upper():
        return None
    rest = rest.strip()
    if letter and rest[:1].upper() == letter:
        rest = rest[1:]
    return int(rest) if rest.isdigit() else None
