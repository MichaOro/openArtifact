"""Shared machinery of the tests of the recipes of the handbook (chapter 23, ``docs/handbook/recipes*.md``).

A recipe page draws its action definitions and its pipeline in blocks (``text example=NAME`` with the connections, ``text setting=NAME.Node.key``
with one setting of one node). Everything the test builds comes from these blocks, so the page is the configuration:

* a setting whose key is one of :data:`STRUCTURED` is JSON (a number, ``true``, the retry of a node, the inputs of a Trigger, the changes of an
  Artifact node); every other setting is text, as typed in the editor;
* the settings ``Trigger.inputs`` and ``Output.outputs`` are the contract of the definition, ``conditions`` of an If node is written as
  ``all of`` and then one ``type | left | operator | right`` per line, ``rules`` of a Switch node as ``rule NAME`` (the name may be empty) and then
  the lines of that rule's conditions, as for an If node (``all of`` is the default);
* an edge into ``Output.fail`` switches the On Fail output of the Output on.

The module also holds the fake of the network for the HTTP node (:func:`fake_http`): the real node runs, the real request is built, only the
connection is a recorded answer, so no test of a recipe touches the network.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from openartifact.engine import http_runner
from tests.handbook_examples import Block, Example, HandbookError, check_page, examples
from tests.handbook_flow_example import Flow, Made, step_named
from tests.handbook_pipeline_example import wiring
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import HostRuntime, use_runtime

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"

#: Settings that are not text: the page writes them as JSON.
STRUCTURED = {
    "retry",
    "changes",
    "inputs",
    "outputs",
    "allow_write",
    "allow_comments",
    "allow_private",
    "max_rows",
    "timeout_seconds",
    "input_values",
}
#: ``node name -> (kind, settings the page does not carry)``.
Spec = dict[str, tuple[str, dict[str, Any]]]


def page(stem: str) -> tuple[Path, str, dict[str, Example]]:
    """The path, the text and the examples of ``docs/handbook/<stem>.md``."""
    path = HANDBOOK / f"{stem}.md"
    return path, path.read_text(encoding="utf-8"), examples(path)


def check_front(stem: str, order: int, since: str) -> None:
    meta = check_page(HANDBOOK / f"{stem}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (stem, order, since)


def conditions_tree(text: str) -> dict[str, Any]:
    """The tree of a ``conditions`` block: ``all of`` / ``any of``, then one ``type | left | operator | right`` per line."""
    first, *rest = [line for line in text.strip().splitlines() if line.strip()]
    mode = {"all of": "all", "any of": "any"}[first.strip()]
    items = []
    for line in rest:
        kind, left, operator, right = line.split(" | ")
        items.append(
            {
                "type": "condition",
                "value_type": kind,
                "operator": operator,
                "left": left,
                "right": right,
            }
        )
    return {"type": "group", "mode": mode, "items": items}


def rules_list(text: str) -> list[dict[str, Any]]:
    """The rules of a Switch node's ``rules`` block: a line ``rule NAME`` opens a rule, the lines up to the next ``rule`` are its conditions (an
    ``all of`` / ``any of`` line first is optional, ``all of`` is the default)."""
    rules: list[dict[str, Any]] = []
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        if line == "rule" or line.startswith("rule "):
            rules.append({"name": line[len("rule") :].strip(), "lines": []})
        else:
            rules[-1]["lines"].append(line)
    out = []
    for rule in rules:
        lines = rule["lines"]
        if not lines or lines[0].strip() not in ("all of", "any of"):
            lines = ["all of", *lines]
        out.append({"name": rule["name"], "conditions": conditions_tree("\n".join(lines))})
    return out


def parsed_settings(example: Example) -> dict[str, Any]:
    """The ``setting=`` blocks of an example with the structured ones read: ``{"Node.key": value}``."""
    found: dict[str, Any] = {}
    for key, text in example.settings().items():
        setting = key.rpartition(".")[2]
        if setting == "conditions":
            found[key] = conditions_tree(text)
        elif setting == "rules":
            found[key] = rules_list(text)
        elif (
            setting in STRUCTURED and (setting != "inputs" or key.endswith("Trigger.inputs"))
        ) or (setting == "fields" and text.lstrip().startswith("[")):
            # ``inputs`` is JSON on the Trigger (its contract); on an Agent node it is lines of ``name = value``;
            # ``fields`` is lines of ``name = value`` on an Edit Fields node and a JSON list on a Hand Over tool
            try:
                found[key] = json.loads(text)
            except ValueError as error:
                raise HandbookError(f"{example.name}: {key} is not JSON ({error})") from None
        else:
            found[key] = text
    return found


def build_definition(
    client: TestClient,
    example: Example,
    spec: Spec,
    *,
    scripts: dict[str, str] | None = None,
    name: str | None = None,
) -> Flow:
    """The action definition the example draws: nodes of ``spec`` with the settings of the page, the connections of the page."""
    action = post(client, "/api/actions", name=name or example.name)
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    lines = wiring(example.code)
    used = {n for edge in lines for n in (edge[0], edge[2])} - set(nodes)
    if used != set(spec):
        raise HandbookError(
            f"{example.name}: the page connects {sorted(used)}, the test builds {sorted(spec)}"
        )
    written = parsed_settings(example)
    for item, key in (("Trigger", "inputs"), ("Output", "outputs")):
        if f"{item}.{key}" in written:
            patched = client.patch(
                f"{graph_url(action)}/nodes/{nodes[item]['id']}",
                json={"config": {key: written[f"{item}.{key}"]}},
            )
            assert patched.status_code == 200, patched.text
    if any(edge[2] == "Output" and edge[3] == "fail" for edge in lines):
        patched = client.patch(
            f"{graph_url(action)}/nodes/{nodes['Output']['id']}", json={"fail_enabled": True}
        )
        assert patched.status_code == 200, patched.text
    for item, (kind, fixed) in spec.items():
        config: dict[str, Any] = {
            **fixed,
            **{
                key.partition(".")[2]: value
                for key, value in written.items()
                if key.startswith(f"{item}.")
            },
        }
        if scripts and item in scripts:
            config["code"] = scripts[item]
        nodes[item] = node(client, action, kind, name=item, config=config)
    for source, source_port, target, target_port in lines:
        connect(client, action, nodes[source], source_port, nodes[target], target_port)
    return Flow(example, action, nodes)


@dataclass
class Stage:
    """One stage of the pipeline of a recipe: its name, the definition its one action runs (``None``: an empty action) and the action's settings."""

    name: str
    flow: Flow | None = None
    settings: dict[str, Any] = field(default_factory=dict)


def build_recipe_pipeline(
    client: TestClient, example: Example, stages: list[Stage], definitions: dict[str, Flow]
) -> dict[str, Any]:
    """The pipeline the example draws: one stage per ``Stage`` (named as the page names it), the action of each running the definition
    named ``Stage.flow``; the page's blocks ``setting=NAME.Action.input_values`` (JSON) and ``...on_failure`` fill the action in.
    The edges the page draws must be exactly those the editor makes."""
    pipeline = build_pipeline(client, stages=len(stages), name=example.name)
    written = parsed_settings(example)
    names: dict[str, str] = {"Trigger": "Trigger", "Complete": "Complete"}
    for (stage_node, action_node), stage in zip(pipeline["stages"], stages, strict=True):
        client.patch(f"{graph_url(pipeline)}/nodes/{stage_node['id']}", json={"name": stage.name})
        names[stage_node["id"]] = stage.name
        if stage.flow is None:
            continue
        link(client, pipeline, action_node, stage.flow.action)
        action_name = stage.flow.action["name"]
        names[action_node["id"]] = action_name
        config = {
            key.partition(".")[2]: value
            for key, value in written.items()
            if key.startswith(f"{action_name}.")
        }
        if config:
            patched = client.patch(
                f"{graph_url(pipeline)}/nodes/{action_node['id']}", json={"config": config}
            )
            assert patched.status_code == 200, patched.text
    graph = client.get(graph_url(pipeline)).json()
    label = {n["id"]: names.get(n["id"], n["name"]) for n in graph["nodes"]}
    made = {
        (label[e["source_id"]], e["source_port"], label[e["target_id"]], e["target_port"])
        for e in graph["edges"]
    }
    if made != set(wiring(example.code)):
        raise HandbookError(
            f"{example.name}: the page draws {sorted(set(wiring(example.code)))}, the editor makes {sorted(made)}"
        )
    return pipeline


def start_and_wait(
    client: TestClient,
    tmp_path: Path,
    pipeline: dict[str, Any],
    *,
    title: str,
    status: str = "done",
) -> Made:
    """Start the pipeline on a new card (Code nodes on the real host of the script) and wait for the run."""
    use_runtime(client, HostRuntime(tmp_path))
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return Made(task, wait_for_run(client, task, status, timeout=60), pipeline)


def expect_block(example: Example, kind: str, step: str | None = None, **attrs: str) -> Block:
    """The ``expected``/``expected-data``/``expected-error`` block of the example for the step (or with the attribute)."""
    for found, block in example.observed:
        if found != kind:
            continue
        if step is not None and block.attrs.get("step") != step:
            continue
        if all(block.attrs.get(key) == value for key, value in attrs.items()):
            return block
    raise HandbookError(f"{example.name}: no {kind} block for {step or attrs}")


def same(actual: str, block: Block, what: str, page_name: str) -> None:
    """The text of the block (or its regular expression with ``match``) is the actual one."""
    import re

    got = actual.rstrip()
    if "match" in block.attrs:
        ok = re.fullmatch(block.text.strip(), got) is not None
    else:
        ok = got == block.text.rstrip()
    if not ok:
        raise HandbookError(
            f"{page_name} line {block.line}: the {what} is\n{got}\nthe page says\n{block.text.rstrip()}"
        )


def step_output(made: Made, example: Example, name: str, page_name: str) -> None:
    """The output of step ``name`` is what the page's ``expected step=name`` block says."""
    same(
        step_named(made.run, name)["output"] or "",
        expect_block(example, "expected", name),
        f"output of {name}",
        page_name,
    )


def step_data(made: Made, example: Example, name: str, page_name: str) -> Any:
    """The data of step ``name`` is what the page's ``expected-data step=name`` block says; returns it."""
    block = expect_block(example, "expected-data", name)
    data = {k: v for k, v in (step_named(made.run, name)["data"] or {}).items() if k != "files"}
    if data != json.loads(block.text):
        raise HandbookError(
            f"{page_name} line {block.line}: the data of {name} is {data!r}, the page says {block.text.strip()}"
        )
    return data


def step_reason(made: Made, example: Example, name: str, page_name: str) -> None:
    """The reason of step ``name`` is what the page's ``expected-error step=name`` block says."""
    same(
        step_named(made.run, name)["reason"] or "",
        expect_block(example, "expected-error", name),
        f"reason of {name}",
        page_name,
    )


# ── the network, faked under the real HTTP node ──────────────────────

PUBLIC_ADDRESS = ipaddress.ip_address("93.184.216.34")


@dataclass
class FakeHttp:
    """What the fake network did: the requests the HTTP node really built, and the answers it is to give (a function of the request and of how many
    requests came before it)."""

    answer: Callable[[httpx.Request, int], httpx.Response]
    requests: list[httpx.Request] = field(default_factory=list)


def fake_http(
    monkeypatch: pytest.MonkeyPatch, answer: Callable[[httpx.Request, int], httpx.Response]
) -> FakeHttp:
    """The HTTP node of the application with a recorded answer instead of a connection. The address check is given a public address (so no name
    is looked up), the request is built by the real code (URL, headers, body), and ``answer(request, n)`` is the server (``n``: how many requests
    it got before). Nothing leaves the machine; the monkeypatch puts everything back after the test."""
    fake = FakeHttp(answer)

    async def vetted(host: str, port: int, allow_private: bool) -> list[Any]:
        return [PUBLIC_ADDRESS]

    def handler(request: httpx.Request) -> httpx.Response:
        count = len(fake.requests)
        fake.requests.append(request)
        return fake.answer(request, count)

    real = httpx.AsyncClient

    def client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return real(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(http_runner, "vetted_addresses", vetted)
    monkeypatch.setattr(httpx, "AsyncClient", client)
    return fake


class _Body(httpx.AsyncByteStream):
    """A body that is streamed, as the answer of a server is (the node reads it in chunks, so a body that is already read would fail)."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._data


def reply(
    body: str | bytes, status: int = 200, kind: str = "application/json", **headers: str
) -> httpx.Response:
    """One answer of the fake server: status, content type and body."""
    data = body.encode() if isinstance(body, str) else body
    return httpx.Response(status, headers={"Content-Type": kind, **headers}, stream=_Body(data))


# ── an instance with an access token and a secret store ──────────────

TOKEN = "recipe-token-" + "t" * 30


@contextmanager
def secure_client(settings: Any, **changes: Any) -> Iterator[TestClient]:
    """A client of an instance that has an access token and a key for the secret store (the secrets of a node need both). ``changes`` are more
    settings of the instance."""
    from openartifact.app import _create_app

    updated = settings.model_copy(update={"api_token": TOKEN, "secret_key": "s" * 40, **changes})
    with TestClient(_create_app(updated), headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c
