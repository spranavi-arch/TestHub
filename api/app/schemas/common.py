import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _strip_nonempty(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


Name = Annotated[str, StringConstraints(max_length=120), AfterValidator(_strip_nonempty)]
Password = Annotated[str, Field(min_length=8, max_length=200)]
THEMES = ("system", "light", "dark")


def make_initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    letters = "".join(p[0] for p in parts[:2]) or "?"
    return letters.upper()
