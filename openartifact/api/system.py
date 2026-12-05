"""``/api/system``: what the application says about itself. Read-only; for the operator, like the other pages of configuration."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from openartifact.api.contract import GATED, errors
from openartifact.security import require_operator
from openartifact_core import Registry

router = APIRouter(
    prefix="/api/system",
    tags=["system"],
    responses=GATED | errors(403),
    dependencies=[Depends(require_operator)],
)


class ContributionRead(BaseModel):
    """One thing in a slot: its key, the distribution that made it, its number, its resolved position in the slot, what decided
    the position (``layout``, ``number``, ``tie-break`` or ``group``; ``provider`` for the provider of a replaceable slot) and the kind of the
    value (never the value)."""

    key: str
    distribution: str
    order: int
    position: int
    source: str
    group: str
    value: str


class GroupRead(BaseModel):
    """A group of a slot: its members sort as one item with this number."""

    key: str
    distribution: str
    order: int
    source: str


class SlotRead(BaseModel):
    """A slot: ``additive`` (many contributions) or ``replaceable`` (one provider); ``owner`` declared it (``core`` or a distribution)."""

    name: str
    kind: str
    owner: str
    description: str
    groups: list[GroupRead]
    contributions: list[ContributionRead]


class DistributionRead(BaseModel):
    name: str
    version: str
    needs: list[str]


class RefusedRead(BaseModel):
    """A distribution that was not loaded, and the sentence that says why."""

    name: str
    version: str
    reason: str


class LayoutIgnoredRead(BaseModel):
    """A name of the layout file that the registry does not have (``key`` is empty for a slot that is not there)."""

    slot: str
    key: str


class SettingsRead(BaseModel):
    """The environment settings a distribution contributes: its prefix and the names of its fields (never a value)."""

    distribution: str
    prefix: str
    host: bool
    fields: list[str]


class RegistryRead(BaseModel):
    """``GET /api/system/registry``: the version of the contract, the slots with their contributions (owner, number,
    position and its source), the distributions loaded in load order with what they need (the graph), and what was refused or ignored."""

    core_api_version: str
    slots: list[SlotRead]
    distributions: list[DistributionRead]
    refused: list[RefusedRead]
    layout_ignored: list[LayoutIgnoredRead]
    settings: list[SettingsRead]


@router.get("/registry", response_model=RegistryRead, summary="The registry of the core")
async def read_registry(request: Request) -> RegistryRead:
    """The slots, their contributions and the distributions loaded or refused; the same tree as ``openartifact registry``."""
    core: Registry = request.app.state.core
    return RegistryRead.model_validate(core.describe())
