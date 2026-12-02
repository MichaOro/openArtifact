"""How the Artifact node's changes become one update or one create of the artifact service (ADR-111): names resolved like the API does,
a field's text read as what the field holds, and the refusals in plain words. The service is a recording stand-in; the whole run through the
real service is in ``test_artifact_node_writes.py``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from openartifact.exceptions import ArtifactError
from openartifact.tasks import node_gateway
from openartifact.tasks.node_gateway import NodeArtifacts

AUTHOR: Any = SimpleNamespace(kind="action")

PIPELINES = [
    {
        "id": "p1",
        "slug": "build",
        "name": "Build",
        "stages": [
            {"id": "s1", "name": "Plan", "actions": [{"id": "a1", "name": "Draft"}]},
            {"id": "s2", "name": "Ship", "actions": []},
        ],
    }
]


def _spec(name: str, kind: str, multiple: bool = False) -> Any:
    return SimpleNamespace(name=name, kind=kind, multiple=multiple)


class Service:
    """Records what the node hands to the artifact service."""

    def __init__(self, pinned: bool = False, deferred: str | None = None) -> None:
        self.calls: list[tuple[str, Any]] = []
        self._pinned = pinned
        self._deferred = deferred

    def _card(self, **extra: Any) -> Any:
        base: dict[str, Any] = {
            "id": "t1", "number": 7, "title": "T", "lane_name": None, "status": "backlog",
            "warnings": [], "pinned": self._pinned,
        }  # fmt: skip
        return SimpleNamespace(**(base | extra))

    async def get(self, ref: str) -> Any:
        if ref not in ("7", "12"):
            raise ArtifactError(404, f"Artifact {ref} not found")
        return self._card(id="parent-id", number=int(ref))

    async def pipelines(self) -> list[dict[str, Any]]:
        return PIPELINES

    async def update(self, ref: str, update: Any, actor: Any, run: str | None = None) -> Any:
        self.calls.append(("update", (ref, update.model_dump(exclude_unset=True), run)))
        return self._card(warnings=["careful"], lane_name="Done")

    async def create(self, data: Any, created_by: Any, actor: Any, key: str | None) -> Any:
        self.calls.append(("create", (data.model_dump(exclude_unset=True), key)))
        return self._card()

    async def archive(self, ref: str, author: Any, run: str | None = None) -> Any:
        self.calls.append(("archive", (ref, run)))
        return self._card()

    async def delete(self, ref: str, run: str | None = None) -> None:
        self.calls.append(("delete", (ref, run)))

    def deferred_end(self, task_id: str) -> str | None:
        return self._deferred


class Fields:
    async def list_fields(self) -> Any:
        return SimpleNamespace(
            fields=[
                _spec("note", "text"),
                _spec("size", "number"),
                _spec("area", "choice"),
                _spec("tags", "choice", multiple=True),
            ]
        )


def _node(service: Service | None = None) -> tuple[NodeArtifacts, Service]:
    service = service or Service()
    return NodeArtifacts(service, Fields(), "https://oa.example/"), service  # type: ignore[arg-type]


def _ref(change: str, value: str = "", **extra: str) -> dict[str, str]:
    return {"change": change, "value": value, **extra}


# ── names ────────────────────────────────────────────────────────────


def test_a_name_is_found_by_id_slug_or_name_in_any_case() -> None:
    for wanted in ("p1", "build", "BUILD"):
        assert node_gateway._named(PIPELINES, wanted, "pipeline")["id"] == "p1"


def test_an_unknown_name_says_what_is_available_and_cuts_a_long_name() -> None:
    with pytest.raises(
        ArtifactError, match=r"^Unknown pipeline 'x{60}'\. Available: Build$"
    ) as caught:
        node_gateway._named(PIPELINES, "x" * 200, "pipeline")
    assert caught.value.status == 422
    with pytest.raises(ArtifactError, match=r"^Unknown stage 'Plan'\. Available: none$"):
        node_gateway._named([], "Plan", "stage")


# ── what a field's text means ────────────────────────────────────────


@pytest.mark.parametrize(
    ("spec", "text", "expected"),
    [
        (None, "  ", None),  # empty clears the field
        (None, " free ", " free "),  # no spec: the text as it is
        (_spec("note", "text"), "a, b", "a, b"),
        (_spec("area", "choice"), "  north ", "north"),
        (_spec("size", "number"), "3.5", 3.5),
        (_spec("tags", "choice", multiple=True), '["a", "b"]', ["a", "b"]),
        (_spec("tags", "choice", multiple=True), "a, b ,, c", ["a", "b", "c"]),
        (_spec("size", "number"), "three", "three"),  # the field's own check says what is wrong
    ],
)
def test_a_fields_text_is_read_as_what_the_field_holds(spec: Any, text: str, expected: Any) -> None:
    assert node_gateway._field_value(spec, text) == expected


# ── an update ────────────────────────────────────────────────────────


async def test_an_update_turns_every_kind_of_change_into_one_service_call() -> None:
    node, service = _node()
    card = await node.update(
        "7",
        [
            _ref("title", "New"), _ref("body", "  "), _ref("lane", "Done"), _ref("state", "Blocked"),
            _ref("add_label", "bug"), _ref("remove_label", "old"), _ref("parent", "#12"),
            _ref("pipeline", "Build"), _ref("stage", "Plan"), _ref("action", "Draft"),
            _ref("field", "3", field="size"), _ref("pin"), _ref("archive"),
        ],
        AUTHOR, "run-1",
    )  # fmt: skip
    assert service.calls == [
        (
            "update",
            (
                "7",
                {
                    "title": "New", "body": None, "status": "Done", "state": "Blocked",
                    "labels_add": ["bug"], "labels_remove": ["old"], "parent_id": "parent-id",
                    "pipeline_id": "p1", "stage_id": "s1", "action_id": "a1",
                    "fields": {"size": 3}, "pinned": True, "archive": True,
                },
                "run-1",
            ),
        )
    ]  # fmt: skip
    # the card is told by its lane's name, with the link and the warnings of the service
    assert card == {
        "number": 7, "title": "T", "url": "https://oa.example/?artifact=7", "lane": "Done",
        "warnings": ["careful"],
    }  # fmt: skip


async def test_no_parent_and_unpin_are_changes_too_and_a_pipeline_alone_clears_stage_and_action() -> (
    None
):
    node, service = _node()
    await node.update("7", [_ref("no_parent"), _ref("unpin"), _ref("pipeline", "p1")], AUTHOR, None)
    (_, (_, sent, _)) = service.calls[0]
    assert sent == {
        "parent_id": None, "pinned": False, "pipeline_id": "p1", "stage_id": None, "action_id": None,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ([_ref("parent", "abc")], r"^'abc' is not the number of a card$"),
        ([_ref("parent", "#99")], r"^Parent #99: Artifact 99 not found$"),
        (
            [_ref("field", "x", field="colour")],
            r"^Unknown field 'colour'\. Fields: area, note, size, tags$",
        ),
        ([_ref("pipeline", "Nope")], r"^Unknown pipeline 'Nope'\. Available: Build$"),
        (
            [_ref("pipeline", "Build"), _ref("stage", "Nope")],
            r"^Unknown stage 'Nope'\. Available: Plan, Ship$",
        ),
        (
            [_ref("pipeline", "Build"), _ref("stage", "Ship"), _ref("action", "Nope")],
            r"^Unknown action 'Nope'\. Available: none$",
        ),
    ],
)
async def test_a_change_that_names_nothing_real_is_refused_in_plain_words(
    changes: list[dict[str, str]], message: str
) -> None:
    node, service = _node()
    with pytest.raises(ArtifactError, match=message) as caught:
        await node.update("7", changes, AUTHOR, None)
    assert caught.value.status == 422 and service.calls == []


async def test_the_schema_refuses_a_payload_it_cannot_hold_with_its_own_words() -> None:
    node, service = _node()
    with pytest.raises(ArtifactError, match=r"^title: ") as caught:
        await node.update("7", [_ref("title", "")], AUTHOR, None)
    assert caught.value.status == 422 and service.calls == []


# ── a create, an archive, a delete ───────────────────────────────────


async def test_a_create_keeps_the_labels_pins_afterwards_and_hands_on_the_key() -> None:
    node, service = _node()
    card = await node.create(
        [_ref("title", "Made"), _ref("add_label", "bug"), _ref("pin")], AUTHOR, "key-1"
    )
    assert [name for name, _ in service.calls] == ["create", "update"]
    assert service.calls[0][1] == ({"title": "Made", "labels": ["bug"]}, "key-1")
    assert service.calls[1][1][:2] == ("t1", {"pinned": True})
    assert card["lane"] == "Done"  # the card of the last call, told by its lane's name


async def test_a_create_that_comes_pinned_is_not_pinned_again() -> None:
    node, service = _node(Service(pinned=True))
    await node.create([_ref("title", "Made"), _ref("pin")], AUTHOR, None)
    assert [name for name, _ in service.calls] == ["create"]


async def test_a_create_without_a_title_is_refused_by_the_schema() -> None:
    node, service = _node()
    with pytest.raises(ArtifactError, match=r"title") as caught:
        await node.create([_ref("body", "only text")], AUTHOR, None)
    assert caught.value.status == 422 and service.calls == []


async def test_archive_and_delete_hand_the_card_back_and_a_delete_is_known() -> None:
    node, service = _node(Service(deferred="delete"))
    assert (await node.archive("7", AUTHOR, "run-1"))["number"] == 7
    assert (await node.delete("7", AUTHOR, "run-1"))["number"] == 7
    assert service.calls == [("archive", ("7", "run-1")), ("delete", ("7", "run-1"))]
    assert node.is_deleted("t1") is True
    assert _node(Service(deferred=None))[0].is_deleted("t1") is False
