"""Custom fields: which fields apply where, and validating the values people submit.

Values are stored as jsonb keyed by field id (as a string):
    checkbox    -> true / false
    date        -> "YYYY-MM-DD"
    dropdown    -> choice id
    integer     -> int
    multiselect -> [choice id, ...]
    steps       -> [{"instruction": html, "expected": html}]  ("expected" only when the field has it)
    text        -> str (one line)
    textarea    -> str (plain text, or cleaned HTML when the field is rich)
    url         -> "http(s)://..."
    user        -> user id (a member of the project)
Choice ids stay the same when a choice is renamed, so stored values keep their meaning.
"""

import re
import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.richtext import clean_html, html_to_plain
from app.models import CustomField, FieldSetField, ProjectMember, User

TYPES = ("checkbox", "date", "dropdown", "integer", "multiselect", "steps", "text", "textarea", "url", "user")
CHOICE_TYPES = ("dropdown", "multiselect")
MAX_CHOICES = 200
MAX_TEXT = 1000
MAX_TEXTAREA = 100_000
MAX_STEPS = 200
_URL = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)


class FieldValueError(ValueError):
    pass


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


# ------------------------------------------------------------------ admin: options per type
def clean_options(field_type: str, options: dict[str, Any] | None, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalise a field's options. Choices keep their ids; new choices get one."""
    options = options or {}
    if field_type in CHOICE_TYPES:
        raw = options.get("choices") or []
        if not isinstance(raw, list) or not raw:
            raise _unprocessable("Add at least one choice")
        if len(raw) > MAX_CHOICES:
            raise _unprocessable(f"A field can have at most {MAX_CHOICES} choices")
        known = {c["id"] for c in (existing or {}).get("choices", [])}
        choices, seen = [], set()
        for c in raw:
            label = str((c.get("label") if isinstance(c, dict) else c) or "").strip()[:200]
            if not label:
                raise _unprocessable("Choices can't be blank")
            if label.lower() in seen:
                raise _unprocessable(f'The choice "{label}" is listed twice')
            seen.add(label.lower())
            cid = c.get("id") if isinstance(c, dict) else None
            choices.append({"id": cid if cid in known else uuid.uuid4().hex[:12], "label": label})
        return {"choices": choices}
    if field_type == "steps":
        return {"expected": bool(options.get("expected", True))}
    if field_type == "textarea":
        return {"rich": bool(options.get("rich", False))}
    return {}


# ------------------------------------------------------------------ which fields apply
async def applicable_fields(
    db: AsyncSession, entity: str, project_id: uuid.UUID, field_set_id: uuid.UUID | None = None
) -> list[CustomField]:
    """Active fields for this entity in this project. Case fields that belong to a field set only
    apply when the case uses that set; fields in no set always apply."""
    query = (
        select(CustomField)
        .where(
            CustomField.entity == entity,
            CustomField.is_active,
            CustomField.deleted_at.is_(None),
            or_(CustomField.project_ids.is_(None), CustomField.project_ids.any(project_id)),
        )
        .order_by(CustomField.position, CustomField.created_at)
    )
    fields = list((await db.scalars(query)).all())
    if entity != "case":
        return fields
    in_sets = set((await db.scalars(select(FieldSetField.field_id))).all())
    chosen = set()
    if field_set_id:
        chosen = set((await db.scalars(select(FieldSetField.field_id).where(FieldSetField.field_set_id == field_set_id))).all())
    return [f for f in fields if f.id not in in_sets or f.id in chosen]


# ------------------------------------------------------------------ one value
def _choice_ids(field: CustomField) -> dict[str, str]:
    return {c["id"]: c["label"] for c in field.options.get("choices", [])}


def clean_value(field: CustomField, value: Any, members: set[uuid.UUID]) -> Any:
    """Return the value to store, or None for "no value". Raises FieldValueError with a readable message."""
    t = field.type
    if value is None or value == "" or value == []:
        return None
    if t == "checkbox":
        if not isinstance(value, bool):
            raise FieldValueError("must be true or false")
        return value
    if t == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise FieldValueError("must be a date (YYYY-MM-DD)") from None
    if t == "integer":
        if isinstance(value, bool):
            raise FieldValueError("must be a whole number")
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise FieldValueError("must be a whole number") from None
        if isinstance(value, float) and not value.is_integer():
            raise FieldValueError("must be a whole number")
        if abs(number) > 2**31 - 1:
            raise FieldValueError("is too large")
        return number
    if t == "dropdown":
        if str(value) not in _choice_ids(field):
            raise FieldValueError("is not one of the choices")
        return str(value)
    if t == "multiselect":
        if not isinstance(value, list):
            raise FieldValueError("must be a list of choices")
        choices = _choice_ids(field)
        out = []
        for v in value:
            if str(v) not in choices:
                raise FieldValueError("has a value that is not one of the choices")
            if str(v) not in out:
                out.append(str(v))
        return out or None
    if t == "steps":
        if not isinstance(value, list):
            raise FieldValueError("must be a list of steps")
        if len(value) > MAX_STEPS:
            raise FieldValueError(f"can have at most {MAX_STEPS} steps")
        with_expected = field.options.get("expected", True)
        out = []
        for step in value:
            if not isinstance(step, dict):
                raise FieldValueError("has a step in the wrong format")
            instruction = clean_html(str(step.get("instruction") or ""))
            expected = clean_html(str(step.get("expected") or "")) if with_expected else ""
            if instruction or expected:
                out.append({"instruction": instruction, "expected": expected} if with_expected else {"instruction": instruction})
        return out or None
    if t == "text":
        text = str(value).strip()
        if "\n" in text:
            text = " ".join(text.split())
        if len(text) > MAX_TEXT:
            raise FieldValueError(f"must be at most {MAX_TEXT} characters")
        return text or None
    if t == "textarea":
        text = str(value)
        if len(text) > MAX_TEXTAREA:
            raise FieldValueError("is too long")
        text = clean_html(text) if field.options.get("rich") else text.strip()
        return text or None
    if t == "url":
        text = str(value).strip()
        if len(text) > 2000 or not _URL.match(text):
            raise FieldValueError("must be a web address starting with http:// or https://")
        return text
    if t == "user":
        try:
            uid = uuid.UUID(str(value))
        except ValueError:
            raise FieldValueError("must be a person in this project") from None
        if uid not in members:
            raise FieldValueError("must be a person in this project")
        return str(uid)
    raise FieldValueError("has an unknown type")  # pragma: no cover


async def project_members(db: AsyncSession, project_id: uuid.UUID) -> set[uuid.UUID]:
    """People who can be picked in a User field: project members and active admins."""
    members = set((await db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id))).all())
    admins = set((await db.scalars(select(User.id).where(User.is_admin, User.is_active))).all())
    return members | admins


async def clean_values(
    db: AsyncSession,
    fields: list[CustomField],
    values: dict[str, Any] | None,
    project_id: uuid.UUID,
    *,
    check_required: bool = True,
) -> dict[str, Any]:
    """Validate submitted values against the fields that apply. Unknown keys are ignored (a field
    may have been switched off meanwhile). Raises 422 listing every problem."""
    values = values or {}
    if not isinstance(values, dict):
        raise _unprocessable("custom_values must be an object")
    members: set[uuid.UUID] = set()
    if any(f.type == "user" and values.get(str(f.id)) not in (None, "") for f in fields):
        members = await project_members(db, project_id)
    out: dict[str, Any] = {}
    problems: list[str] = []
    missing: list[str] = []
    for f in fields:
        try:
            cleaned = clean_value(f, values.get(str(f.id)), members)
        except FieldValueError as exc:
            problems.append(f"{f.name} {exc}")
            continue
        if cleaned is None:
            if f.required and check_required:
                missing.append(f.name)
            continue
        out[str(f.id)] = cleaned
    if missing:
        problems.insert(0, f"Fill in the required field{'s' if len(missing) > 1 else ''}: {', '.join(missing)}")
    if problems:
        raise _unprocessable(". ".join(problems))
    return out


def display_value(field: CustomField, value: Any) -> str:
    """Plain-text form of a stored value (CSV export)."""
    if value is None:
        return ""
    t = field.type
    if t == "checkbox":
        return "Yes" if value else "No"
    if t == "dropdown":
        return _choice_ids(field).get(value, "")
    if t == "multiselect":
        labels = _choice_ids(field)
        return ", ".join(labels[v] for v in value if v in labels)
    if t == "steps":
        return "\n".join(f"{i}. {html_to_plain(s.get('instruction', ''))}" for i, s in enumerate(value, start=1))
    if t == "textarea" and field.options.get("rich"):
        return html_to_plain(value)
    return str(value)
