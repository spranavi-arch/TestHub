import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from pydantic_core import PydanticCustomError

from app.core.passwords import password_problem


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _strip_nonempty(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


Name = Annotated[str, StringConstraints(max_length=120), AfterValidator(_strip_nonempty)]


def _strong_password(value: str) -> str:
    problem = password_problem(value)
    if problem:
        raise PydanticCustomError("password", problem)
    return value


# A new password (sign-up, invite, change, reset). Signing in takes any string.
Password = Annotated[str, AfterValidator(_strong_password)]
THEMES = ("system", "light", "dark")


def make_initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    letters = "".join(p[0] for p in parts[:2]) or "?"
    return letters.upper()
