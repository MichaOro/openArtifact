"""The chapter ``docs/handbook/lists-and-loops.md`` (card #243, epic #240): its front matter follows the contract, and every example in it runs and
gives the output the page states.

A pipeline example is declared on the page by a block ``text example=NAME`` that holds its connections (``Node.port -> Node.port``, one per line;
``Trigger`` and ``Output`` are the two fixed nodes). The test builds exactly these connections through the application, with the texts of the
``setting=NAME.Node.key`` blocks of the page as the settings of the nodes, runs the pipeline with the real engine (Code nodes on the real host of the
script, ``tests/script_support.py``) and compares what it made with the ``expected`` blocks that name it: the output or the data of a step
(``step=Node``), the comments of the card (``comments``), the files of the Workbench (``files``) and the findings of the check before publishing
(``check``). Settings that are not text (a number, a choice) are given here, and each of them must stand on the page as ``**Label**: `value` ``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.engine import lists, runner
from openartifact.engine.limits import resolve_size
from tests.handbook_examples import (
    Block,
    HandbookError,
    check_example,
    check_page,
    examples,
    run_page,
)
from tests.helpers import (
    build_pipeline,
    condition,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    tree,
    wait_for_run,
)
from tests.script_support import HostRuntime, use_runtime
from tests.test_handbook_examples_code_node import examples_of
from tests.test_script_input_files import _comments
from tests.test_workbench_runs import _files

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "handbook" / "lists-and-loops.md"
TEXT = PAGE.read_text(encoding="utf-8")
EXAMPLES = examples(PAGE)
MANIFESTS = ROOT / "openartifact" / "graph" / "nodes"

NOTE: tuple[str, dict[str, Any]] = ("artifact", {"operation": "Add comment"})
SPLIT: tuple[str, dict[str, Any]] = ("split_list", {})
EACH_NAME: tuple[str, dict[str, Any]] = ("for_each", {})
KEEP = {"operation": "Add", "overwrite": True}

#: The nodes of a pipeline example, in the order they are made: ``name: (kind, settings that are not text blocks of the page)``.
SPECS: dict[str, dict[str, tuple[str, dict[str, Any]]]] = {
    "list-refs": {"Names": SPLIT, "Note": NOTE},
    "split-lines": {"Names": SPLIT},
    "join": {
        "Names": SPLIT,
        "Join": ("join_list", {"prefix": "- ", "separator": "\\n", "fence": "none"}),
        "Note": NOTE,
    },
    "list-in-code-run": {"Names": SPLIT, "Reader": ("script", {})},
    "list-in-code-bad": {"Names": SPLIT, "Reader": ("script", {})},
    "each-comment": {"Names": SPLIT, "Each name": EACH_NAME, "Note": NOTE},
    "each-collect": {
        "Names": SPLIT,
        "Greet": ("set", {}),
        "Each name": ("for_each", {"separator": "\\n", "fence": "none"}),
        "Note": NOTE,
    },
    "each-filter": {
        "Each file": ("for_each", {"result": "list"}),
        "Draft?": ("if", {"value_type": "string", "operator": "contains"}),
        "Keep": ("set", {}),
        "Note": NOTE,
    },
    "each-skip": {
        "Keep a": ("workbench", {**KEEP}),
        "Keep c": ("workbench", {**KEEP}),
        "Read": ("workbench", {"operation": "Read", "on_failure": "error_output"}),
        "Each file": ("for_each", {"separator": "\\n", "fence": "none"}),
        "Note": NOTE,
    },
    "each-objects": {
        "Notes": SPLIT,
        "Each note": EACH_NAME,
        "Save": ("workbench", {"operation": "Add"}),
    },
    "repeat-n": {"Again": ("repeat", {"max_rounds": 3}), "Note": NOTE},
    "repeat-n-open": {"Again": ("repeat", {"max_rounds": 3}), "Note": NOTE},
    "repeat-until": {
        "Again": ("repeat", {"max_rounds": 5}),
        "Countdown": ("script", {}),
        "Done?": ("if", {"value_type": "number", "operator": "="}),
        "Note": NOTE,
    },
    "repeat-gain": {
        "Improve": (
            "repeat",
            {"max_rounds": 10, "direction": "lower", "min_improvement": 1, "patience": 2},
        ),
        "Gaps": ("script", {}),
        "Note": NOTE,
        "Stop": NOTE,
    },
    "steps": {"Each": EACH_NAME, "Note": NOTE},
    "err-loop-outside": {"Each": EACH_NAME, "Note": NOTE, "After": NOTE},
    "err-no-back": {"Each": EACH_NAME, "Note": NOTE},
    "err-question": {
        "Each": EACH_NAME,
        "Ask": ("artifact", {"operation": "Ask yes or no"}),
    },
    "err-big-run": {"Big": ("script", {}), "Each": EACH_NAME, "Note": NOTE},
    "err-repeat-open": {"Again": ("repeat", {}), "Note": NOTE},
    "err-nested": {"Outer": EACH_NAME, "Inner": EACH_NAME, "Note": NOTE},
    "code-list-join": {
        "Names": ("script", {}),
        "Join": ("join_list", {"separator": "\\n", "fence": "none"}),
        "Note": NOTE,
    },
    "wb-loop": {
        "Keep a": ("workbench", {**KEEP, "file_name": "a.txt"}),
        "Keep b": ("workbench", {**KEEP, "file_name": "b.txt"}),
        "Files": ("workbench", {"operation": "List"}),
        "Each file": EACH_NAME,
        "Read": ("workbench", {"operation": "Read", "hand_over_as": "current"}),
        "Shout": ("script", {}),
        "Save": ("workbench", {"operation": "Add", "overwrite": True}),
    },
}
#: A variant is the pipeline of another example with changes (``None`` removes a setting); its own blocks add to the ones of the base.
VARIANTS: dict[str, tuple[str, dict[str, dict[str, Any]]]] = {
    "join-fenced": ("join", {"Join": {"prefix": None, "fence": None}}),
    "each-collect-list": ("each-collect", {"Each name": {"result": "list"}}),
    "each-objects-bad": ("each-objects", {}),
    "repeat-n-default": ("repeat-n", {"Again": {"max_rounds": None}}),
}

#: What a run ends as, when it is not ``done``.
ENDS = {
    "list-in-code-bad": "failed",
    "each-objects-bad": "failed",
    "repeat-n-open": "failed",
    "err-loop-outside": "failed",
    "err-question": "failed",
    "err-big-run": "failed",
    "steps": "failed",
    "err-wrong-loop": "failed",
}

#: Code of a node, by the python example of the page (the nodes whose script is a block of the page).
SCRIPTS = {
    ("list-in-code-run", "Reader"): "list-in-code",
    ("list-in-code-bad", "Reader"): "list-in-code",
    ("repeat-until", "Countdown"): "repeat-until-code",
    ("repeat-gain", "Gaps"): "repeat-gain-code",
    ("err-big-run", "Big"): "err-big",
    ("code-list-join", "Names"): "code-list",
    ("wb-loop", "Shout"): "wb-loop-code",
}

#: The check of a loop is run on pipelines that are not run; the examples that are only checked have no run.
CHECK_ONLY = {"err-repeat-open", "err-nested"}


def _manifest(kind: str) -> dict[str, Any]:
    return _sizes_resolved(yaml.safe_load((MANIFESTS / f"{kind}.yaml").read_text(encoding="utf-8")))


def _sizes_resolved(manifest: dict[str, Any]) -> dict[str, Any]:
    """The manifest with the sizes it names (``maximum: whole_value``, ``default: context_default``, ADR-178) as their values at the default sizes,
    which are the numbers the pages state."""
    for item in manifest.get("settings", []):
        for field in ("maximum", "default"):
            if field in item and item.get("type") in ("integer", "number", "size"):
                item[field] = resolve_size(item[field])
    return manifest


def _setting_of(kind: str, key: str) -> dict[str, Any]:
    """The manifest's entry of a setting (the shared ones merged in); the type and the operator of an If are fields of a condition of its tree
    (card #450), not settings of the kind: the dialog of the conditions calls them *Type* and *Operator*."""
    shared = yaml.safe_load((MANIFESTS / "_shared.yaml").read_text(encoding="utf-8"))["settings"]
    if kind == "if" and key == "operator":
        return {"label": "Operator"}
    if kind == "if" and key == "value_type":
        return {"label": "Type", "option_labels": {"number": "Number", "string": "String"}}
    for item in _manifest(kind)["settings"]:
        if item.get("key") == key:
            return item  # type: ignore[no-any-return]
        if item.get("use") == key:
            return {**shared[key], **item}
    pytest.fail(f"{kind} has no setting {key}")


def _lines(text: str) -> list[tuple[str, str, str, str]]:
    found = []
    for line in text.splitlines():
        left, arrow, right = line.partition(" -> ")
        if not arrow:
            continue
        source, _, source_port = left.strip().rpartition(".")
        target, _, target_port = right.strip().rpartition(".")
        found.append((source, source_port, target, target_port))
    return found


def _base(name: str) -> str:
    return VARIANTS[name][0] if name in VARIANTS else name


def _wiring(name: str) -> list[tuple[str, str, str, str]]:
    own = _lines(EXAMPLES[name].code)
    return own or _wiring(VARIANTS[name][0])


def _specs(name: str) -> dict[str, tuple[str, dict[str, Any]]]:
    if name not in VARIANTS:
        return SPECS[name]
    base, changes = VARIANTS[name]
    made = {n: (kind, dict(fixed)) for n, (kind, fixed) in _specs(base).items()}
    for item, edits in changes.items():
        for key, value in edits.items():
            if value is None:
                made[item][1].pop(key, None)
            else:
                made[item][1][key] = value
    return made


def _page_settings(name: str) -> dict[str, dict[str, str]]:
    """``{node: {key: text}}`` from the ``setting=NAME.Node.key`` blocks of the page; those of the base example first, the own ones over them."""
    found: dict[str, dict[str, str]] = {}
    chain = [name]
    while chain[-1] in VARIANTS:
        chain.append(VARIANTS[chain[-1]][0])
    for step in reversed(chain):
        for dotted, text in EXAMPLES[step].settings().items():
            item, _, key = dotted.rpartition(".")
            found.setdefault(item, {})[key] = text
    return found


def _blocks(name: str, kind: str, attr: str) -> list[Block]:
    return [b for k, b in EXAMPLES[name].observed if k == kind and attr in b.attrs]


PIPELINES = sorted(set(SPECS) | set(VARIANTS))


# ── the page ─────────────────────────────────────────────────────────


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"], meta["since"]) == ("lists-and-loops", 30, "0.2.0")
    assert {"lists", "loops"} <= set(meta["tags"])


def test_the_page_has_the_scenarios_of_the_card() -> None:
    assert {
        "list-refs",
        "join",
        "list-in-code-bad",
        "each-comment",
        "each-collect",
        "each-collect-list",
        "each-skip",
        "each-filter",
        "each-objects",
        "each-objects-bad",
        "repeat-n",
        "repeat-n-open",
        "repeat-until",
        "repeat-gain",
        "wb-loop",
        "err-loop-outside",
        "err-no-back",
        "err-question",
        "err-big-run",
        "steps",
    } <= set(EXAMPLES)
    assert set(EXAMPLES) - set(PIPELINES) <= {
        "code-list",
        "list-in-code",
        "repeat-until-code",
        "repeat-gain-code",
        "err-big",
        "wb-loop-code",
    }


def test_the_scripts_of_the_page_that_run_alone_give_the_data_the_page_states() -> None:
    assert run_page(PAGE) == ["code-list"]
    check_example(EXAMPLES["code-list"])


def test_a_pipeline_example_is_declared_by_a_block_of_any_language() -> None:
    found = examples_of(
        "```text example=x\nTrigger.out -> A.in\n```\n\n"
        "```text setting=x.A.key\nvalue\n```\n\n"
        "```text expected=x step=A\nout\n```\n\n"
        "```text expected=x comments\nc\n```\n"
    )
    assert found["x"].app and found["x"].settings() == {"A.key": "value"}
    assert [k for k, _ in found["x"].observed] == ["expected", "expected"]
    assert found["x"].output is None, (
        "a block about the whole pipeline is not the output of a script"
    )
    with pytest.raises(HandbookError, match="two blocks"):
        examples_of("```text example=x\na\n```\n\n```python example=x\nb\n```\n")


def test_the_labels_and_the_values_of_the_settings_the_test_gives_stand_on_the_page() -> None:
    shown: set[str] = set()
    for name in PIPELINES:
        for item, (kind, fixed) in _specs(name).items():
            for key, value in fixed.items():
                setting = _setting_of(kind, key)
                label = setting["label"]
                assert f"**{label}**" in TEXT, f"{name}/{item}: the label '{label}' of {key}"
                if isinstance(value, bool):
                    display = "on" if value else "off"
                else:
                    display = str(setting.get("option_labels", {}).get(value, value))
                shown.add(f"{name}/{item}/{key}")
                assert f"`{display}`" in TEXT or f"**{display}**" in TEXT, (
                    f"{name}/{item}: the value '{display}' of {key}"
                )
    assert shown


def test_the_ports_the_page_names_are_the_ports_of_the_manifests() -> None:
    labels = {
        "for_each": {
            "in": "Start",
            "next": "Next item",
            "each": "Each item",
            "done": "Done",
            "fail": "On Fail",
        },
        "repeat": {
            "in": "Start",
            "next": "Next round",
            "round": "Run round",
            "limit": "Limit reached",
            "fail": "On Fail",
        },
    }
    for kind, expected in labels.items():
        ports = _manifest(kind)["ports"]
        made = {p["name"]: p["label"] for p in ports["inputs"] + ports["outputs"]}
        assert made == expected, kind
        row = next(
            line for line in TEXT.splitlines() if line.startswith(f"| {_manifest(kind)['label']} |")
        )
        assert ", ".join(expected.values()) in row
        assert ", ".join(f"`{name}`" for name in expected) in row


def test_the_limits_the_page_states_are_the_ones_of_the_code() -> None:
    assert (lists.ITEM_MAX_BYTES, lists.LIST_MAX_BYTES) == (960 * 1024, 960 * 1024)
    assert (
        "| One entry | 960 KiB as JSON |" in TEXT and "| A whole list | 960 KiB as JSON |" in TEXT
    )
    each = {s["key"]: s for s in _manifest("for_each")["settings"] if "key" in s}
    assert (each["size_limit"]["default"], each["size_limit"]["maximum"]) == (983040, 983040)
    assert each["item_limit"]["default"] == 983040 and each["max_minutes"]["default"] == 60
    repeat = {s["key"]: s for s in _manifest("repeat")["settings"] if "key" in s}
    assert repeat["max_rounds"]["default"] == 5
    assert (repeat["max_rounds"]["minimum"], repeat["max_rounds"]["maximum"]) == (1, 100)
    assert (repeat["max_minutes"]["minimum"], repeat["max_minutes"]["maximum"]) == (1, 1440)
    assert "**Longest time** 60 minutes (1 to 1440)" in TEXT
    assert "**Most rounds** 5 (1 to 100)" in TEXT
    assert "| 200 (the operator sets 1 to 1000" in TEXT
    assert f"`{runner.INTERRUPTED_NOTE}`" in TEXT


# ── building and running a pipeline example ──────────────────────────


class Built:
    def __init__(self, client: TestClient, action: dict[str, Any]) -> None:
        self.client, self.action = client, action
        self.nodes: dict[str, dict[str, Any]] = {}
        self.run: dict[str, Any] = {}
        self.task: dict[str, Any] = {}

    def steps(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.run["node_results"] if r["node_id"] == self.nodes[name]["id"]]

    def findings(self) -> list[str]:
        found = self.client.get(f"/api/actions/{self.action['id']}/check").json()["findings"]
        return [f"{f['level']}: {f['message']}" for f in found]


def _config(
    name: str, item: str, kind: str, fixed: dict[str, Any], made: dict[str, Any]
) -> dict[str, Any]:
    config = {**fixed, **_page_settings(name).get(item, {})}
    if (name, item) in SCRIPTS or (_base(name), item) in SCRIPTS:
        config["code"] = EXAMPLES[SCRIPTS.get((name, item)) or SCRIPTS[(_base(name), item)]].code
    for key, value in config.items():
        if isinstance(value, str):
            for other, entry in made.items():
                value = value.replace(f"${{node:{other}.", f"${{node:{entry['id']}.")
            config[key] = value
    if kind == "if":  # the page gives the texts of the one condition; the tree is made of them
        config["conditions"] = tree(
            condition(
                config.pop("left", ""),
                config.pop("operator", "equals"),
                config.pop("right", ""),
                config.pop("value_type", "string"),
            )
        )
    return config


def _build(client: TestClient, name: str) -> Built:
    action = post(client, "/api/actions", name=name)
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    wiring = _wiring(name)
    if any(target == "Output" and port == "fail" for _, _, target, port in wiring):
        patched = client.patch(
            f"{graph_url(action)}/nodes/{output['id']}", json={"fail_enabled": True}
        )
        assert patched.status_code == 200, patched.text
    built = Built(client, action)
    built.nodes = {"Trigger": trigger, "Output": output}
    specs = _specs(name)
    used = {n for edge in wiring for n in (edge[0], edge[2])} - {"Trigger", "Output"}
    assert used == set(specs), (
        f"{name}: the page connects {sorted(used)}, the test builds {sorted(specs)}"
    )
    for item, (kind, fixed) in specs.items():
        config = _config(name, item, kind, fixed, built.nodes)
        built.nodes[item] = node(client, action, kind, name=item, config=config)
    for source, source_port, target, target_port in wiring:
        connect(client, action, built.nodes[source], source_port, built.nodes[target], target_port)
    return built


def _run(client: TestClient, built: Built, name: str, tmp_path: Path) -> Built:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], built.action)
    built.task = make_task(client)
    post(client, f"/api/tasks/{built.task['id']}/run", pipeline_id=pipeline["id"])
    built.run = wait_for_run(client, built.task, ENDS.get(name, "done"), timeout=60)
    return built


def _same(actual: str, block: Block, what: str) -> None:
    assert actual.rstrip() == block.text.rstrip(), f"{what} (page line {block.line})"


@pytest.mark.parametrize("name", [n for n in PIPELINES if n not in CHECK_ONLY])
def test_a_pipeline_example_gives_the_output_the_page_states(
    name: str, client: TestClient, tmp_path: Path
) -> None:
    if name == "steps":
        response = client.put("/api/settings/run-limits", json={"max_steps": 10})
        assert response.status_code == 200, response.text
    built = _run(client, _build(client, name), name, tmp_path)
    seen = 0
    for kind, block in EXAMPLES[name].observed:
        seen += 1
        if "comments" in block.attrs:
            _same("\n".join(_comments(client, built.task)), block, f"{name}: the comments")
        elif "files" in block.attrs:
            made = "\n".join(f"{path}: {text}" for path, text in _files(client))
            _same(made, block, f"{name}: the files of the Workbench")
        elif "note" in block.attrs:
            _same(built.run["note"], block, f"{name}: the note of the run")
        elif "check" in block.attrs:
            _same("\n".join(built.findings()), block, f"{name}: the findings")
        else:
            last = built.steps(block.attrs["step"])[-1]
            if kind == "expected-error":
                assert last["outcome"] == "fail", f"{name}: '{block.attrs['step']}' did not fail"
                _same(last["reason"], block, f"{name}: the reason of {block.attrs['step']}")
            elif kind == "expected-data":
                data = {k: v for k, v in last["data"].items() if k != "files"}
                assert data == json.loads(block.text), f"{name}: the data (page line {block.line})"
            elif "reason" in block.attrs:
                _same(last["reason"], block, f"{name}: the reason of {block.attrs['step']}")
            else:
                _same(last["output"], block, f"{name}: the output of {block.attrs['step']}")
    assert seen, f"{name} states no expected output"


def test_a_pipeline_example_that_is_only_checked_gives_the_findings_the_page_states(
    client: TestClient,
) -> None:
    for name in sorted(CHECK_ONLY):
        built = _build(client, name)
        for block in _blocks(name, "expected", "check"):
            _same("\n".join(built.findings()), block, f"{name}: the findings")


# ── what the page says besides the blocks ────────────────────────────


def test_a_list_made_by_split_list_has_no_finding_before_publishing(client: TestClient) -> None:
    for name in ("list-refs", "join", "each-comment", "each-collect", "each-objects"):
        assert _build(client, name).findings() == [], name


def test_a_loop_that_is_wired_as_the_page_says_has_no_finding_before_publishing(
    client: TestClient,
) -> None:
    for name in ("each-comment", "each-skip", "repeat-n", "repeat-until", "repeat-gain", "wb-loop"):
        found = [f for f in _build(client, name).findings() if "loop" in f or "'next'" in f]
        assert found == [], name


def test_the_step_of_a_repeat_without_limit_connection_has_the_error_kind_the_page_names(
    client: TestClient, tmp_path: Path
) -> None:
    built = _run(client, _build(client, "repeat-n-open"), "repeat-n-open", tmp_path)
    [failed] = [s for s in built.steps("Again") if s["outcome"] == "fail"]
    assert failed["error_kind"] == "limit_reached"


def test_a_list_that_is_too_long_fails_with_limit_reached_before_the_first_entry(
    client: TestClient, tmp_path: Path
) -> None:
    built = _run(client, _build(client, "err-big-run"), "err-big-run", tmp_path)
    [step] = built.steps("Each")
    assert step["error_kind"] == "limit_reached"
    assert _comments(client, built.task) == [], "no entry ran"


def test_the_steps_of_the_loop_carry_the_item_and_the_round_numbers_the_page_names(
    client: TestClient, tmp_path: Path
) -> None:
    each = _run(client, _build(client, "each-comment"), "each-comment", tmp_path)
    notes = each.steps("Note")
    assert [s["item_index"] for s in notes] == [1, 2, 3]
    assert [s["data"]["item_preview"] for s in each.steps("Each name")[:3]] == [
        "Anna",
        "Ben",
        "Cem",
    ]
    repeat = _run(client, _build(client, "repeat-n"), "repeat-n", tmp_path)
    assert [s["round"] for s in repeat.steps("Note")] == [1, 2, 3]


def test_the_list_made_by_a_code_node_passes_the_check_and_runs(
    client: TestClient, tmp_path: Path
) -> None:
    # the check used to report "'names' of 'Names' is not a list" for it (card #243); the product is corrected, the page says so
    built = _build(client, "code-list-join")
    assert built.findings() == []
    _run(client, built, "code-list-join", tmp_path)
    assert _comments(client, built.task) == ["Anna\nBen\nCem"]


def test_the_length_of_the_list_of_a_code_node_passes_the_check_too(client: TestClient) -> None:
    built = _build(client, "code-list-join")
    patched = client.patch(
        f"{graph_url(built.action)}/nodes/{built.nodes['Note']['id']}",
        json={"config": {"operation": "Add comment", "text": "${(Names).data.names.length}"}},
    )
    assert patched.status_code == 200, patched.text
    assert built.findings() == []


def test_an_item_of_a_for_each_in_the_branch_of_a_repeat_fails_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    action = post(client, "/api/actions", name="Wrong loop")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    again = node(client, action, "repeat", name="Again", config={"max_rounds": 2})
    config = {"operation": "Add comment", "text": "${loop.item}"}
    note = node(client, action, "artifact", name="Note", config=config)
    connect(client, action, trigger, "out", again, "in")
    connect(client, action, again, "round", note, "in")
    connect(client, action, note, "pass", again, "next")
    connect(client, action, again, "limit", output, "pass")
    built = Built(client, action)
    built.nodes = {"Note": note}
    _run(client, built, "err-wrong-loop", tmp_path)
    assert "there is no For Each here" in built.steps("Note")[-1]["reason"]
    assert 'fails with "there is no For Each here"' in TEXT
