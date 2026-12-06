"""What the tests of the owners of the run engine share: the token of the tests, the way to the engine, and the helpers that more than one
owner needs."""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path
from typing import Any, cast

from fastapi.testclient import TestClient

from openartifact.engine import admission, quota, runner, slots, stop_switch
from openartifact.engine import queue as run_queue
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError

TOKEN = "owner-token-" + "x" * 30


HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


def _engine(client: TestClient) -> RunEngine:
    return client.app.state.engine  # type: ignore[attr-defined,no-any-return]


def _self_attribute_nodes(tree: ast.AST, name: str) -> list[ast.Attribute]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == name
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ]


def _asynchronous_methods(owner: type) -> list[str]:
    """The functions defined in the class of an owner that are coroutine functions (an owner decides synchronously: there are none)."""
    return sorted(
        name
        for name, member in vars(owner).items()
        if inspect.isfunction(member) and inspect.iscoroutinefunction(member)
    )


def _quota_settings(
    total: object, claude: object = None, opencode: object = None, internal: object = None
) -> dict[str, object]:
    """The personal settings of the quota under their real names (``None``: the field is empty)."""
    return {
        quota.SETTING_QUOTA: total,
        quota.SETTING_WEIGHT[quota.CLAUDE_CODE]: claude,
        quota.SETTING_WEIGHT[quota.OPENCODE]: opencode,
        quota.SETTING_WEIGHT[quota.INTERNAL]: internal,
    }


def _agent_snapshot(*runtimes: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A frozen snapshot whose action runs one agent per runtime, and that action."""
    agents = [
        {"kind": "agent", "id": f"n{i}", "agent": {"id": f"a{i}", "runtime": runtime}}
        for i, runtime in enumerate(runtimes)
    ]
    snapshot = {"definitions": {"d1": {"nodes": [{"kind": "timer", "id": "t"}, *agents]}}}
    return snapshot, {"id": "act", "kind": "action", "definition_id": "d1"}


def _fake_job() -> asyncio.Task[None]:
    """What a running job is to the count: one entry (never run, never awaited)."""
    return cast("asyncio.Task[None]", object())


def _fake_parked() -> asyncio.Future[None]:
    return cast("asyncio.Future[None]", object())


def _module_tree() -> ast.Module:
    return ast.parse(Path(inspect.getfile(runner)).read_text(encoding="utf-8"))


def _class_named(tree: ast.Module, name: str) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not in runner.py")


BUSY = (409, "The artifact is already being processed", None)


STOPPED = (409, stop_switch.MESSAGE, stop_switch.CODE)


def _admission(max_runs: int = 2) -> admission.Admission:
    """An admission over four fresh owners, without an engine."""
    return admission.Admission(
        stop_switch.StopGate(), quota.QuotaGate(), slots.RunSlots(max_runs), run_queue.QueueMirror()
    )


def _refusal(owner: admission.Admission, task_id: str) -> tuple[int, str, str | None] | None:
    """What ``check_can_start`` answers for the card: ``None`` when it lets it through."""
    try:
        owner.check_can_start(task_id)
    except ArtifactError as refused:
        return refused.status, refused.message, refused.code
    return None


def _imports(module: object) -> list[str]:
    """The modules a module imports, in full (``from openartifact.engine import quota`` is ``openartifact.engine.quota``)."""
    tree = ast.parse(Path(inspect.getfile(cast(Any, module))).read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import"
            if node.module == "openartifact.engine":
                found.extend(f"openartifact.engine.{alias.name}" for alias in node.names)
            else:
                found.append(node.module or "")
    return found


def _engine_method(name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    cls = _class_named(_module_tree(), "RunEngine")
    for node in cls.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
            return node
    raise AssertionError(f"RunEngine.{name} is not in runner.py")


def _lines(nodes: list[ast.stmt]) -> list[str]:
    return [ast.unparse(node) for node in nodes]


def _index_of(body: list[ast.stmt], text: str) -> int:
    found = [i for i, node in enumerate(body) if ast.unparse(node) == text]
    assert len(found) == 1, (text, [ast.unparse(node)[:60] for node in body])
    return found[0]
