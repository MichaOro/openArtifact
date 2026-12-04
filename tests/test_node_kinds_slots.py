"""Kinds of nodes are slots of distribution 0 (ADR-131, addendum 7, A4): a distribution that needs it adds a manifest, an executor,
rules and editor functions; they show in the API of that application only; a name that is taken is refused with a log line.

Storing and reading back a node of an extra kind is tested in ``tests/test_open_node_kinds.py`` (A5)."""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.graph import kind_slots, manifest
from openartifact.graph.kind_slots import KindsError
from openartifact.graph.node_types import NODE_TYPES, kind_of
from openartifact.graph.schemas import NodeCreate
from openartifact.graph.validators import VALIDATORS, SettingError
from openartifact.models import NodeKind
from openartifact_core import Distribution, DistributionContext

NOTE = {
    "schema": 1,
    "kind": "extra_note",
    "label": "Extra note",
    "behaviour": "flow",
    "scopes": ["action"],
    "menu": {"group": "Extra", "order": 1},
    "ports": {
        "inputs": [{"name": "in", "label": "Input"}],
        "outputs": [{"name": "pass", "label": "On Pass"}],
    },
    "ui": {"icon": "pencil", "caption": {"template": "{text|default:empty}"}},
    "settings": [{"key": "text", "label": "Text", "type": "text", "check": "extra_rule"}],
}


async def _run(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
    return NodeResult("pass", output=f"ran {node['config']['text']}")


def _rule(value: str) -> None:
    if "bad" in value:
        raise SettingError("no bad words")


def directory(root: Path, *manifests: dict[str, Any]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for data in manifests:
        (root / f"{data['kind']}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return root


def extra(
    path: object, *, executor: bool = True, rule: bool = True, name: str = "notes"
) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(kind_slots.MANIFESTS_SLOT, name, path, order=500)
        if executor:
            ctx.contribute(kind_slots.EXECUTORS_SLOT, "extra_note", _run, order=500)
        if rule:
            ctx.contribute(kind_slots.VALIDATORS_SLOT, "extra_rule", _rule, order=500)

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def with_distributions(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Distribution]], None]:
    def announce(found: list[Distribution]) -> None:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)

    return announce


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    """Whatever a test activates is taken out again."""
    yield
    kind_slots.activate(kind_slots.KindSet())


def test_distribution_0_contributes_its_kinds_through_the_slots_and_they_equal_the_tables() -> None:
    core = build_core()
    kinds = {c.key for c in core.contributions(kind_slots.EXECUTORS_SLOT)}
    assert kinds == {str(k) for k in EXECUTORS}
    assert {c.key for c in core.contributions(kind_slots.VALIDATORS_SLOT)} == set(VALIDATORS)
    functions = {c.key for c in core.contributions(kind_slots.CLIENT_FUNCTIONS_SLOT)}
    assert functions == {
        f"{c}.{n}" for c, names in manifest.CLIENT_FUNCTIONS.items() for n in names
    }
    (shipped,) = core.contributions(kind_slots.MANIFESTS_SLOT)
    assert (shipped.distribution, shipped.value) == ("openartifact", manifest.NODES_DIR)
    assert {m.kind for m in manifest.read_all(shipped.value)} == {str(k) for k in NODE_TYPES}
    assert all(
        c.distribution == "openartifact" for c in core.contributions(kind_slots.EXECUTORS_SLOT)
    )
    empty = kind_slots.kinds_of(core)  # only distribution 0: nothing extra
    assert (empty.node_types, empty.executors) == ({}, {})


def test_a_manifest_directory_an_executor_and_a_rule_make_a_kind(tmp_path: Path) -> None:
    kinds = kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", NOTE))]))
    node = kinds.node_types["extra_note"]
    assert (node.kind, node.label) == ("extra_note", "Extra note")
    assert node.menu == {"group": "Extra", "group_index": len(manifest.menu_groups()), "order": 1}
    assert node.settings[0].check is _rule
    assert kinds.executors["extra_note"].run is _run
    assert kinds.executors["extra_note"].by_outcome is True
    assert (
        "extra_note" not in NODE_TYPES and "extra_note" not in manifest.validators()
    )  # nothing global yet
    assert "extra_rule" not in VALIDATORS


def test_a_manifest_object_and_an_iterable_work_too() -> None:
    obj = manifest.NodeManifest.model_validate({**NOTE, "settings": []})
    other = manifest.NodeManifest.model_validate({**NOTE, "kind": "extra_two", "settings": []})
    kinds = kind_slots.kinds_of(build_core([extra([obj, other], executor=False, rule=False)]))
    assert list(kinds.node_types) == ["extra_note", "extra_two"]
    assert kinds.executors == {}


def test_a_manifest_naming_an_unknown_rule_raises_with_the_distribution(tmp_path: Path) -> None:
    """Owner decision (add. 15): the kinds of a distribution that cannot be read used to be logged and left out; they raise now."""
    with pytest.raises(KindsError, match="unknown rule 'extra_rule'") as caught:
        kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", NOTE), rule=False)]))
    assert caught.value.distribution == "notes"


def test_a_taken_name_raises_with_the_distribution_of_the_later_contribution(
    tmp_path: Path,
) -> None:
    clash = {**NOTE, "kind": "agent"}
    again = {**NOTE, "kind": "extra_note", "label": "Second"}
    first = extra(directory(tmp_path / "one", NOTE, clash), name="notes")
    second = extra(directory(tmp_path / "two", again), name="other", executor=False, rule=False)
    with pytest.raises(
        KindsError, match=r"kind 'agent' of notes refused: the name is taken by openartifact"
    ) as caught:
        kind_slots.kinds_of(build_core([first, second]))
    assert caught.value.distribution == "notes"
    fine = extra(directory(tmp_path / "three", NOTE), name="notes")
    with pytest.raises(
        KindsError, match=r"kind 'extra_note' of other refused: the name is taken by notes"
    ) as caught:
        kind_slots.kinds_of(build_core([fine, second]))
    assert caught.value.distribution == "other"  # the first by order and name keeps it


def test_an_executor_of_a_built_in_kind_is_refused_by_the_registry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(kind_slots.EXECUTORS_SLOT, "agent", _run, order=500)

    with caplog.at_level(logging.WARNING):
        core = build_core([Distribution("grab", "0.1", register, needs=("openartifact",))])
    assert [r.name for r in core.refused] == ["grab"]
    assert (
        next(
            c for c in core.contributions(kind_slots.EXECUTORS_SLOT) if c.key == "agent"
        ).distribution
        == "openartifact"
    )


def test_a_bad_kind_name_and_an_executor_without_a_kind_raise(tmp_path: Path) -> None:
    long = {**NOTE, "kind": "x" * 33}
    with pytest.raises(KindsError, match="up to 32 characters") as caught:
        kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", long))]))
    assert caught.value.distribution == "notes"
    only_executor = extra(directory(tmp_path / "e"), rule=False)
    with pytest.raises(
        KindsError, match=r"executor 'extra_note' of notes refused: no manifest"
    ) as caught:
        kind_slots.kinds_of(build_core([only_executor]))
    assert caught.value.distribution == "notes"


def test_activate_replaces_the_extras_of_the_application_before(tmp_path: Path) -> None:
    builtin = set(NODE_TYPES)
    with_note = kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", NOTE))]))
    kind_slots.activate(with_note)
    assert kind_of("extra_note") == "extra_note"
    assert NodeCreate(kind="extra_note").kind == "extra_note"
    assert EXECUTORS["extra_note"].run is _run
    listed = NodeCreate.model_json_schema()["$defs"]["NodeKind"]["enum"]
    assert listed == [*(k.value for k in NodeKind), "extra_note"]
    kind_slots.activate(kind_slots.kinds_of(build_core()))
    assert set(NODE_TYPES) == builtin and "extra_note" not in EXECUTORS
    with pytest.raises(ValueError):
        kind_of("extra_note")


def test_the_run_path_finds_and_runs_the_executor_of_an_extra_kind(tmp_path: Path) -> None:
    kind_slots.activate(kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", NOTE))])))
    node: dict[str, Any] = {"kind": "extra_note", "config": {"text": "hi"}}
    registered = EXECUTORS.get(
        kind_of(str(node["kind"]))
    )  # what the runner does (engine/runner.py)
    assert isinstance(registered, Registered)

    async def call() -> NodeResult:
        return await registered.run(node, cast(Any, None))

    result = asyncio.run(call())
    assert (result.outcome, result.output) == ("pass", "ran hi")


def test_the_rule_of_the_extra_kind_checks_its_setting(tmp_path: Path) -> None:
    kinds = kind_slots.kinds_of(build_core([extra(directory(tmp_path / "n", NOTE))]))
    check = kinds.node_types["extra_note"].settings[0].check
    assert check is not None
    check("fine")
    with pytest.raises(SettingError, match="no bad words"):
        check("bad")


def _client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(_create_app(settings)) as c:
        yield c


def test_the_extra_kind_is_in_the_api_of_its_app_only(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Distribution]], None],
    tmp_path: Path,
) -> None:
    with_distributions([extra(directory(tmp_path / "n", NOTE)), DISTRIBUTION])
    for c in _client(migrated_settings):
        listed = {t["kind"]: t for t in c.get("/api/node-types").json()}
        assert listed["extra_note"]["label"] == "Extra note"
        schema = c.get("/openapi.json").json()
        assert "extra_note" in schema["components"]["schemas"]["NodeKind"]["enum"]
        pipeline = c.post("/api/pipelines", json={"name": "p"}).json()
        refused = c.post(f"/api/pipelines/{pipeline['id']}/nodes", json={"kind": "nope"})
        assert refused.status_code == 422  # unknown still fails in the schema
        assert NodeCreate(kind="extra_note").kind == "extra_note"  # accepted by the schema
    # a second app of the same process without the distribution: nothing leaked
    with_distributions([DISTRIBUTION])
    for c in _client(migrated_settings):
        assert "extra_note" not in {t["kind"] for t in c.get("/api/node-types").json()}
        assert (
            "extra_note"
            not in c.get("/openapi.json").json()["components"]["schemas"]["NodeKind"]["enum"]
        )
        with pytest.raises(ValueError):
            kind_of("extra_note")
    assert "extra_note" not in EXECUTORS and "extra_note" not in NODE_TYPES
    assert copy.copy(NODE_TYPES) and "extra_rule" not in manifest.validators()
