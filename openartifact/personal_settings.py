"""The personal settings of the acting person: display preferences kept in ``app_settings`` under ``personal.<person>.<name>``.

The person is the acting person of the request (``identity.py``); where no person acts (a run, a managed token) it is the operator. With one
operator every value is what it was before the settings were bound to a person (migration 0104 moved the rows).

What exists, its kind and its default is declared once, in the form manifest ``ui/forms/personal.yaml`` (ADR-062): this module
reads the defaults from there, the settings API (``api/settings.py``) and the artifact service read and write through it.
A key without a row has its default; only what was set is written.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact import identity
from openartifact.models.settings import AppSetting
from openartifact.ui.forms import FORMS

FORM = "personal"
PREFIX = "personal."


def defaults() -> dict[str, Any]:
    """Every personal setting with its default, as the manifest declares them (a field that only displays, ``config.display_only``, is none)."""
    return {
        field.key: field.default
        for section in FORMS[FORM].sections
        for field in section.fields
        if not field.config.get("display_only")
    }


def key_of(name: str, person: identity.ActingPerson | None = None) -> str:
    """The key of one setting of a person (the acting person by default)."""
    return f"{PREFIX}{(person or identity.current_or_operator()).id}.{name}"


async def load(
    session: AsyncSession, person: identity.ActingPerson | None = None
) -> dict[str, Any]:
    """The settings of ``person`` (the acting person by default) as stored, with the default for what was never set (keys of the manifest only)."""
    values = defaults()
    keys = {
        key_of(name, person): name for name in values
    }  # exact keys: ``_`` in an id is no wildcard
    rows = await session.execute(select(AppSetting).where(AppSetting.key.in_(keys)))
    for row in rows.scalars():
        try:
            values[keys[row.key]] = json.loads(row.value)
        except ValueError:  # a hand-edited row: the default applies
            continue
    return values


async def save(
    session: AsyncSession,
    changes: Mapping[str, Any],
    person: identity.ActingPerson | None = None,
) -> None:
    """Store the given settings of ``person`` (the acting person by default; the caller has validated them); a name the manifest does not
    declare is refused."""
    known = defaults()
    for name, value in changes.items():
        if name not in known:
            raise KeyError(name)
        key = key_of(name, person)
        stored = json.dumps(value)
        existing = await session.get(AppSetting, key)
        if existing is None:
            session.add(AppSetting(key=key, value=stored))
        else:
            existing.value = stored


async def marks_resolved_references(session: AsyncSession) -> bool:
    """Whether the text a ``${card.x}`` stands for is marked where artifacts are read (board card, artifact dialog)."""
    return bool((await load(session))["mark_resolved_references"])


async def stop_switch_available(session: AsyncSession) -> bool:
    """Whether the emergency stop is offered (the button, the API and MCP set it only then; ADR-076)."""
    return bool((await load(session))["show_stop_switch"])
