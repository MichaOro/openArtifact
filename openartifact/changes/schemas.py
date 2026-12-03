"""The shapes of an entry of the change log on its way out."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from openartifact.schemas_common import UtcDateTime

ObjectType = Literal["pipeline", "action", "guard", "agent"]
OBJECT_TYPES: tuple[str, ...] = ("pipeline", "action", "guard", "agent")
PAGE_DEFAULT = 50
PAGE_MAX = 200


class ChangeRead(BaseModel):
    """One entry of the change log of a definition: ``data`` holds names (nodes, fields), never values."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    object_type: ObjectType
    object_id: str
    kind: str
    actor_kind: str
    actor_name: str
    data: dict[str, Any]
    created_at: UtcDateTime

    @field_validator("data", mode="before")
    @classmethod
    def _parsed(cls, value: object) -> object:
        """The row keeps ``data`` as JSON text."""
        if isinstance(value, str):
            try:
                loaded = json.loads(value)
            except ValueError:
                return {}
            return loaded if isinstance(loaded, dict) else {}
        return value


class ChangePage(BaseModel):
    """One page of the change log, newest first; ``next`` is the cursor of the next (older) page or ``None``."""

    items: list[ChangeRead]
    next: str | None
