"""The schemas of the rule system (``/api/rules/schemas``, ADR-060): fields, operators and consequences per purpose,
for the rule builder."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from openartifact.api.contract import GATED, errors
from openartifact.guards import variables as guard_variables
from openartifact.rules.catalog import SCHEMAS


class RuleFieldRead(BaseModel):
    key: str
    kind: str
    operators: list[str]
    label: str
    options: list[str]
    minimum: float | None
    maximum: float | None
    prefix: str | None
    #: What the name after the prefix is: ``lanes`` (a lane's id) or ``None`` (a result field's name).
    names: str | None = None
    units: list[str]


class ConsequenceRead(BaseModel):
    key: str
    label: str
    available: bool
    needs: str | None
    #: Still accepted for the rules that have it, not offered for a new one (card rules: *Set card as done*).
    legacy: bool = False


class GuardVariableRead(BaseModel):
    """A value the system gives a guard's own action as ``${var.NAME}`` (``guards/variables.py``, ADR-177)."""

    #: The whole name (``guard_runs``); for a family the start of every name (``guard_lane_``, then the lane's id with ``-`` as ``_``).
    name: str
    #: ``text`` or ``number``.
    type: str
    label: str
    #: When it is there: ``always``, ``cost`` (the scope has a cost), ``agent`` (an agent did something), ``agent_tool_call`` (an agent
    #: called a tool), ``lane`` (the condition names a lane).
    when: str
    #: The field of the guard schema it comes from; ``None`` for the name of the guard and the ids of the execution and the card.
    field: str | None
    #: ``seconds`` for a time.
    unit: str | None
    #: ``lanes`` for the family of one value per lane.
    family: str | None


class RuleSchemaRead(BaseModel):
    """What a condition of this purpose may test and what its rule may do."""

    purpose: str
    fields: list[RuleFieldRead]
    consequences: list[ConsequenceRead]
    triggers: str
    planned: bool
    #: The values a guard's own action reads as ``${var.guard_*}`` (``guard`` only; empty for the others).
    variables: list[GuardVariableRead] = []


def _schema_data(purpose: str) -> dict[str, Any]:
    data = SCHEMAS[purpose].to_data()
    data["variables"] = guard_variables.to_data() if purpose == "guard" else []
    return data


router = APIRouter(prefix="/api/rules", tags=["rules"], responses=GATED)


@router.get(
    "/schemas", response_model=list[RuleSchemaRead], summary="The schemas of the rule system"
)
async def list_schemas() -> list[dict[str, Any]]:
    """Per purpose (``retention``, ``guard``, the planned ``lane``): the fields a condition may test (key, value
    kind, operators, options, bounds) and the consequences (``available: false`` with ``needs`` for one that is
    not built yet); the guard's also the values its own action reads (``variables``)."""
    return [_schema_data(purpose) for purpose in SCHEMAS]


@router.get(
    "/schemas/{purpose}",
    response_model=RuleSchemaRead,
    summary="One schema of the rule system",
    responses=errors(404, 422),
)
async def get_schema(purpose: str) -> dict[str, Any]:
    """The schema of one purpose; 404 for an unknown one. The guard's carries ``variables``: the values a guard's own action reads as
    ``${var.guard_*}``, each with its type, its label and when it is there."""
    if purpose not in SCHEMAS:
        raise HTTPException(status_code=404, detail="Unknown rule schema")
    return _schema_data(purpose)
