"""The names of declared values are checked in one module (ADR-186): ``openartifact/validation/names.py``.

The profiles are table-tested; a guard fails when a place that names a declared value writes its own pattern again; the editor's built-in
default equals the server's profiles; and a name in both cases works end to end (a real run of a Code node, the reference grammar)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.context import ContextError, Reference, parse
from openartifact.graph import field_schema
from openartifact.validation import names
from tests.helpers import graph_url, make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "openartifact"


@pytest.mark.parametrize("profile", ["data_name", "python_variable"])
@pytest.mark.parametrize("value", ["a", "itCount", "iT_C1", "it_C", "_x", "x1", "A", "a" * 32])
def test_a_name_of_letters_of_both_cases_digits_and_underscore_is_accepted(
    profile: str, value: str
) -> None:
    assert names.validate(profile, value) is None
    assert names.check(profile, value) == value


@pytest.mark.parametrize("profile", ["data_name", "python_variable"])
@pytest.mark.parametrize(
    "value",
    [
        "",
        "1a",
        "%",
        "a%",
        "a$",
        "a-b",
        "a b",
        " a",
        "a.b",
        "a/b",
        "a\n",
        "ä",
        "größe",
        "á",
        "a" * 65,
        7,
        None,
    ],
)
def test_a_name_with_another_character_or_shape_is_refused_whatever_the_profile(
    profile: str, value: Any
) -> None:
    problem = names.validate(profile, value)
    assert (
        problem is not None
        and "is not valid: letters (a to z, either case), digits and _" in problem
    )
    with pytest.raises(names.InvalidNameError, match="is not valid: letters"):
        names.check(profile, value)


def test_the_length_is_the_one_of_the_profile() -> None:
    assert names.validate("data_name", "a" * 32) is None
    assert "at most 32 characters" in (names.validate("data_name", "a" * 33) or "")
    assert names.validate("python_variable", "a" * 64) is None
    assert "at most 64 characters" in (names.validate("python_variable", "a" * 65) or "")


@pytest.mark.parametrize(
    "value",
    ["class", "def", "None", "True", "result", "context", "__x", "__output_variables__", "__"],
)
def test_a_variable_of_the_code_is_no_keyword_no_name_of_the_application_and_no_double_underscore(
    value: str,
) -> None:
    problem = names.validate("python_variable", value)
    assert (
        problem is not None
        and "not a keyword of the code, not context or result, not starting with __" in problem
    )
    assert (
        names.validate("data_name", value) is None
    )  # a value of that name is fine, only a variable of the code is not


def test_the_message_names_the_value_and_a_long_value_is_cut() -> None:
    assert (names.validate("data_name", "a b") or "").startswith("The name 'a b' is not valid")
    assert len(names.validate("data_name", "x " * 100) or "") < 300


def test_a_name_is_never_changed_in_case_and_two_cases_are_two_names() -> None:
    stored = field_schema.normalise([{"name": "itCount"}, {"name": "itcount"}, {"name": "ITCOUNT"}])
    assert [f["name"] for f in stored] == ["itCount", "itcount", "ITCOUNT"]
    with pytest.raises(ValueError, match="The field 'itCount' is there twice"):
        field_schema.normalise([{"name": "itCount"}, {"name": "itCount"}])


def test_a_field_with_a_name_the_old_rule_knew_stays_valid_and_the_variable_rule_holds() -> None:
    assert field_schema.normalise([{"name": "it_count_2"}])[0]["name"] == "it_count_2"
    given = field_schema.normalise([{"variable": "iT_C1", "type": "number"}], variable=True)
    assert (given[0]["name"], given[0]["variable"]) == ("iT_C1", "iT_C1")
    with pytest.raises(
        ValueError, match=r"Field 1: The name 'class' is not valid: .*not a keyword of the code"
    ):
        field_schema.normalise([{"name": "n", "variable": "class"}], variable=True)
    with pytest.raises(ValueError, match="Field 1: The name 'a-b' is not valid"):
        field_schema.normalise([{"name": "a-b"}])


def test_the_reference_grammar_takes_names_of_both_cases() -> None:
    assert parse("input.itCount") == Reference("input", "itCount")
    assert parse("input.itcount") == Reference("input", "itcount")
    assert parse("input._x") == Reference("input", "_x")
    node = parse("(Counter).data.itCount")
    assert (node.field, node.path) == ("data", ("itCount",))
    for bad in ("input.it-Count", "input.it Count", "input.1a", "input.a%"):
        with pytest.raises(ContextError, match="malformed reference"):
            parse(bad)


# --- the guard: no pattern of a name outside the module --------------------------------------------------------

_SHAPE = re.compile(r"\[A-Za-z_\]\[A-Za-z0-9_\]|\[a-z\]\[a-z0-9_\]|\[a-z_\]\[a-z0-9_\]")
#: A line that names something else on purpose: a field of a card, a variable a node reports, or the legacy variable rule (ADR-186, "stays separate").
_SEPARATE = re.compile(r"card|\bvar\b|VARIABLE|variable|VAR_NAME", re.IGNORECASE)
#: The places that name a declared value; each used to hold its own pattern.
_IN_SCOPE = [
    "graph/field_schema.py",
    "graph/node_types.py",
    "agents/schemas.py",
    "agents/render.py",
    "agents/answer_format.py",
    "agents/local_tools.py",
    "engine/context.py",
    "engine/script_values.py",
    "api/agents.py",
    "static/js/components/schema-fields-model.js",
    "static/js/components/card-field-choice-model.js",
    "static/js/editor/mapping-text-model.js",
    "static/js/editor/mapping-field-model.js",
    "static/js/editor/mapping-lines-model.js",
    "static/js/agents/model.js",
]


def test_no_place_that_names_a_declared_value_writes_its_own_pattern() -> None:
    found = [
        f"{place}:{number}: {line.strip()[:100]}"
        for place in _IN_SCOPE
        for number, line in enumerate(
            (PACKAGE / place).read_text(encoding="utf-8").splitlines(), start=1
        )
        if _SHAPE.search(line) and not _SEPARATE.search(line)
    ]
    assert not found, (
        "the rule of the names of declared values lives in openartifact/validation/names.py (static/js/validation/names.js in the browser, ADR-186); "
        "add a profile there, do not write a pattern at the place of use:\n" + "\n".join(found)
    )


# --- the editor reads the server's rule --------------------------------------------------------------------------


@pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to read the built-in default of the editor"
)
def test_the_default_of_the_editor_is_the_profiles_of_the_server() -> None:
    script = (
        "import { DEFAULT_PROFILES } from "
        f"{json.dumps((PACKAGE / 'static/js/validation/names.js').as_uri())}; console.log(JSON.stringify(DEFAULT_PROFILES));"
    )
    shown = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    assert json.loads(shown) == names.profiles_json()


def test_every_page_carries_the_profiles_of_the_server_in_one_block(client: TestClient) -> None:
    page = client.get("/").text
    block = re.search(
        r'<script type="application/json" id="name-rules">(.*?)</script>', page, re.DOTALL
    )
    assert block, "the page has no block with the name rules"
    assert json.loads(block[1]) == names.profiles_json()


# --- end to end: a real run of a Code node ----------------------------------------------------------------------


def test_a_code_node_hands_back_values_named_in_both_cases(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, (counter, _comment) = chain(
        client,
        [
            (
                "script",
                {
                    "code": "itCount = 3\niT_C1 = 4\nit_C = 5",
                    "output_values": [
                        {"variable": "itCount", "name": "itCount", "type": "number"},
                        {"variable": "iT_C1", "name": "iT_C1", "type": "number"},
                        {"variable": "it_C", "name": "itcount", "type": "number"},
                    ],
                },
            ),
            (
                "artifact",
                {
                    "operation": "Add comment",
                    "text": "${(Counter).data.itCount}/${(Counter).data.iT_C1}/${(Counter).data.itcount}",
                },
            ),
        ],
    )
    response = client.patch(
        f"{graph_url(definition)}/nodes/{counter['id']}", json={"name": "Counter"}
    )
    assert response.status_code == 200, response.text
    task = make_task(client, title="Team")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    step = next(r for r in run["node_results"] if r["node_id"] == counter["id"])
    assert (step["data"]["itCount"], step["data"]["iT_C1"], step["data"]["itcount"]) == (3, 4, 5)
    comments = client.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["body"] for c in comments][-1] == "3/4/5"
