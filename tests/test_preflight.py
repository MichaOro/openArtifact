"""The check before publishing (ADR-082): every kind of finding, and what the publish endpoint does with them.

The check reads the draft as data and runs nothing; the publish answers 409 with the findings unless the caller acknowledges them.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import make_agent
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    node,
    post,
    switch_config,
    switch_rule,
)
from tests.test_action_contract import INPUTS, OUTPUTS, _greeting_action, _stage_with
from tests.test_branching import (
    Lined,
    Routed,
    Waiting,
    _lapping,
    _lined_if,
    _routed,
    _timer,
    _timer_loop,
)


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"http_allow_private_networks": True})
    with TestClient(_create_app(settings)) as made:
        yield made


def _action(
    client: TestClient, *url_texts: str, purpose: str = "pipeline"
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An action trigger -> one HTTP node per text (the text is the URL) -> output."""
    action = post(client, "/api/actions", name=f"A {uuid.uuid4().hex[:6]}", purpose=purpose)
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    previous, port, made = trigger, "out", []
    for i, text in enumerate(url_texts):
        item = node(client, action, "http", name=f"Call {i + 1}", config={"url": text})
        connect(client, action, previous, port, item, "in")
        previous, port = item, "pass"
        made.append(item)
    connect(client, action, previous, port, output, "pass")
    return action, made


def _findings(
    client: TestClient, graph: dict[str, Any], kind: str = "actions"
) -> list[dict[str, Any]]:
    response = client.get(f"/api/{kind}/{graph['id']}/check")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["errors"] + body["warnings"] == len(body["findings"])
    found = body["findings"]
    assert isinstance(found, list)
    return found


def _codes(findings: list[dict[str, Any]]) -> list[str]:
    return [f["code"] for f in findings]


def test_a_clean_draft_has_no_findings(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/a", "http://example.test/${card.title}")
    assert _findings(client, action) == []


def test_a_secret_that_does_not_exist_is_an_error_naming_the_node(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${secret:NOPE}")
    found = _findings(client, action)
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("error", "secret_missing", "Call 1")
    ]
    assert found[0]["message"] == "the secret 'NOPE' does not exist"


def test_a_card_field_the_artifact_does_not_have_is_an_error(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${card.nothing}")
    found = _findings(client, action)
    assert _codes(found) == ["card_field_missing"]
    assert "the artifact has no field 'nothing'" in found[0]["message"]


def test_a_reference_to_a_node_that_is_gone_is_an_error_without_an_id_in_the_message(
    client: TestClient,
) -> None:
    gone = str(uuid.uuid4())
    action, _ = _action(client, f"http://example.test/${{node:{gone}.output}}")
    found = _findings(client, action)
    assert _codes(found) == ["node_missing"]
    assert "does not exist any more" in found[0]["message"]
    assert gone not in found[0]["message"]  # the reference reads (deleted node), never the id
    assert "${node:(deleted node)." in found[0]["message"]


def test_two_nodes_of_one_name_make_a_name_reference_an_error(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a", "http://example.test/b")
    client.patch(f"{graph_url(action)}/nodes/{made[1]['id']}", json={"name": "Call 1"})
    third = node(
        client,
        action,
        "http",
        name="Reader",
        config={"url": "http://example.test/${(Call 1).output}"},
    )
    connect(client, action, kind_of(client, action, "trigger"), "out", third, "in")
    found = _findings(client, action)
    assert "name_ambiguous" in _codes(found)
    ambiguous = next(f for f in found if f["code"] == "name_ambiguous")
    assert (
        ambiguous["node_name"] == "Reader" and "2 nodes are called 'Call_1'" in ambiguous["message"]
    )


def test_a_name_that_no_node_has_is_an_error(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${(Nobody).output}")
    assert _codes(_findings(client, action)) == ["node_missing"]


def test_a_node_after_this_one_is_a_warning_it_may_not_have_run(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a", "http://example.test/b")
    reference = f"http://example.test/${{node:{made[1]['id']}.output}}"
    client.patch(f"{graph_url(action)}/nodes/{made[0]['id']}", json={"config": {"url": reference}})
    found = _findings(client, action)
    assert [(f["level"], f["code"]) for f in found] == [("warning", "node_not_before")]
    assert "'Call 2' is not in front of this node on every path" in found[0]["message"]
    assert made[1]["id"] not in found[0]["message"]  # the reference in the message names the node
    assert found[0]["message"].startswith("${node:Call 2.output}: ")


def test_an_input_the_graph_does_not_declare_is_an_error_and_a_declared_one_is_fine(
    client: TestClient,
) -> None:
    action, _ = _action(client, "http://example.test/${input.who}")
    found = _findings(client, action)
    assert _codes(found) == ["input_missing"]
    assert "declares no input 'who' (its inputs: none)" in found[0]["message"]
    trigger = kind_of(client, action, "trigger")
    client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    )
    assert _findings(client, action) == []


def test_a_variable_no_edit_fields_node_sets_is_a_warning_unless_a_script_might(
    client: TestClient,
) -> None:
    action, _ = _action(client, "http://example.test/${var.token}")
    assert [(f["level"], f["code"]) for f in _findings(client, action)] == [
        ("warning", "variable_unknown")
    ]
    script = node(client, action, "code", name="Script", config={"language": "sh", "code": "true"})
    connect(client, action, kind_of(client, action, "trigger"), "out", script, "in")
    assert _findings(client, action) == []  # a script may set it: the check cannot tell


def test_a_guard_action_reads_the_guard_values_without_a_warning_and_other_variables_are_still_warned(
    client: TestClient,
) -> None:
    """ADR-177 §5.5: the values the system gives a guard action (guards/variables.py) are known there, the fixed names and any lane or agent
    value; an unknown ``guard_`` name and another variable are still warned about, and so is a guard value in an action for pipelines."""
    known = (
        "http://example.test/${var.guard_runs}",
        "http://example.test/${var.guard_lane_backlog}",
        "http://example.test/${var.guard_agent_turns}",
        "http://example.test/${var.guard_firing}",
    )
    guard_action, _ = _action(client, *known, purpose="guard")
    assert _findings(client, guard_action) == []
    guard_action, _ = _action(
        client,
        "http://example.test/${var.guard_nonsense}",
        "http://example.test/${var.token}",
        purpose="guard",
    )
    found = _findings(client, guard_action)
    assert [(f["level"], f["code"]) for f in found] == [("warning", "variable_unknown")] * 2
    assert "no Edit Fields node of this action sets 'guard_nonsense'" in found[0]["message"]
    assert "sets 'token'" in found[1]["message"]
    pipeline_action, _ = _action(client, "http://example.test/${var.guard_runs}")
    found = _findings(client, pipeline_action)
    assert [(f["level"], f["code"]) for f in found] == [("warning", "variable_unknown")]
    assert "no Edit Fields node of this action sets 'guard_runs'" in found[0]["message"]


def test_a_required_input_without_a_value_is_an_error_at_the_node_that_runs_the_action(
    client: TestClient,
) -> None:
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline, placed = _stage_with(client, definition, [{"times": "3"}])
    found = _findings(client, pipeline, "pipelines")
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("error", "input_not_given", "Greet")
    ]
    assert found[0]["node_id"] == placed[0]["id"]
    assert "needs the input 'who' (required)" in found[0]["message"]


def test_an_input_with_a_default_needs_no_value_and_an_unknown_one_is_a_warning(
    client: TestClient,
) -> None:
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline, _ = _stage_with(client, definition, [{"who": "Ann", "other": "x"}])
    found = _findings(client, pipeline, "pipelines")
    assert [(f["level"], f["code"]) for f in found] == [("warning", "input_unknown")]
    assert "gives a value to 'other', which the action does not declare" in found[0]["message"]


def test_reading_an_output_the_action_does_not_declare_is_an_error(client: TestClient) -> None:
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline, placed = _stage_with(client, definition, [{"who": "Ann"}, {"who": "Bob"}])
    client.patch(
        f"{graph_url(pipeline)}/nodes/{placed[1]['id']}",
        json={"config": {"input_values": {"who": f"${{node:{placed[0]['id']}.data.nothing}}"}}},
    )
    found = _findings(client, pipeline, "pipelines")
    assert [(f["level"], f["code"]) for f in found] == [("error", "output_missing")]
    assert "'Greet' has no output 'nothing' (its outputs: count, greeting)" in found[0]["message"]


def test_reading_the_result_of_an_action_without_a_contract_is_an_error(client: TestClient) -> None:
    plain = _greeting_action(client, None, None, fields="greeting = plain")
    pipeline, placed = _stage_with(client, plain, [{}, {}])
    client.patch(
        f"{graph_url(pipeline)}/nodes/{placed[1]['id']}",
        json={"config": {"input_values": {"x": f"${{node:{placed[0]['id']}.data.x}}"}}},
    )
    found = _findings(client, pipeline, "pipelines")
    # the error first; the mapped 'x' is also told as unknown, because that action declares no inputs
    assert _codes(found) == ["placement_no_contract", "input_unknown"]


def test_the_findings_come_errors_first(client: TestClient) -> None:
    action, made = _action(
        client, "http://example.test/${var.token}", "http://example.test/${card.nothing}"
    )
    assert [f["level"] for f in _findings(client, action)] == ["error", "warning"]
    assert made  # both nodes exist


# ── the publish endpoint ─────────────────────────────────────────────


def test_publishing_over_findings_is_refused_with_the_findings_until_acknowledged(
    client: TestClient,
) -> None:
    action, _ = _action(client, "http://example.test/${card.nothing}")
    refused = client.post(f"/api/actions/{action['id']}/publish")
    assert refused.status_code == 409
    body = refused.json()
    assert body["code"] == "findings"
    assert body["detail"].startswith("The check found 1 thing(s) to look at before publishing")
    assert [f["code"] for f in body["findings"]] == ["card_field_missing"]
    assert client.get(f"/api/actions/{action['id']}").json()["graph"]["published_version"] is None
    accepted = client.post(f"/api/actions/{action['id']}/publish", json={"acknowledge": True})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"]["number"] == 1


def test_a_clean_draft_publishes_without_acknowledging(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${card.title}")
    assert client.post(f"/api/actions/{action['id']}/publish").status_code == 200


def test_publishing_what_did_not_change_says_so_even_with_findings(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${card.nothing}")
    client.post(f"/api/actions/{action['id']}/publish", json={"acknowledge": True})
    again = client.post(f"/api/actions/{action['id']}/publish")
    assert again.status_code == 409 and "Nothing changed since version 1" in again.json()["detail"]


def test_saving_a_draft_is_never_checked(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a")
    saved = client.patch(
        f"{graph_url(action)}/nodes/{made[0]['id']}",
        json={"config": {"url": "http://example.test/${secret:NOPE}/${(Nobody).output}"}},
    )
    assert saved.status_code == 200  # the draft may be wrong: only what is published runs


def test_a_pipeline_node_is_checked_like_an_action_node(client: TestClient) -> None:
    inner = post(client, "/api/pipelines", name="Inner check")
    client.patch(
        f"{graph_url(inner)}/nodes/{kind_of(client, inner, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": True}]}},
    ).raise_for_status()
    outer = post(client, "/api/pipelines", name="Outer check")
    caller = node(client, outer, "pipeline", name="Call")
    connect(client, outer, kind_of(client, outer, "trigger"), "out", caller, "in")
    client.patch(
        f"{graph_url(outer)}/nodes/{caller['id']}", json={"definition_id": inner["id"]}
    ).raise_for_status()
    found = _findings(client, outer, "pipelines")
    assert [(f["level"], f["code"], f["node_id"]) for f in found] == [
        ("error", "input_not_given", caller["id"])
    ]
    client.patch(
        f"{graph_url(outer)}/nodes/{caller['id']}",
        json={"config": {"input_values": {"who": "Ann", "extra": "x"}}},
    ).raise_for_status()
    assert [(f["level"], f["code"]) for f in _findings(client, outer, "pipelines")] == [
        ("warning", "input_unknown")
    ]


# ── the reference a finding is about (ADR-164) ───────────────────────


def _reader(client: TestClient, action: dict[str, Any], name: str, config: dict[str, Any]) -> Any:
    reader = node(client, action, "http", name=name, config=config)
    connect(client, action, kind_of(client, action, "trigger"), "out", reader, "in")
    return reader


def _with_reference(found: list[dict[str, Any]], code: str) -> dict[str, Any]:
    [item] = [f for f in found if f["code"] == code]
    assert item["reference"] is not None, item
    return dict(item["reference"])


def test_a_node_that_is_gone_is_told_with_the_reference_that_names_it(client: TestClient) -> None:
    gone = str(uuid.uuid4())
    text = f"${{node:{gone}.data.items}}"
    action, made = _action(client, f"http://example.test/{text}")
    assert _with_reference(_findings(client, action), "node_missing") == {
        "key": "url",
        "text": text,
        "source_id": gone,
        "about": "data",
    }
    assert made


def test_a_name_that_no_node_has_is_told_with_its_reference_and_no_node(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${(Nobody).output}")
    reference = _with_reference(_findings(client, action), "node_missing")
    assert reference == {
        "key": "url",
        "text": "${(Nobody).output}",
        "source_id": None,
        "about": "data",
    }


def test_a_readable_name_that_no_node_has_is_told_with_its_reference(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${node:Nobody.output}")
    reference = _with_reference(_findings(client, action), "reference_unknown_node")
    assert (reference["key"], reference["text"], reference["source_id"]) == (
        "url",
        "${node:Nobody.output}",
        None,
    )


def test_an_ambiguous_name_is_told_with_its_reference_and_no_single_node(
    client: TestClient,
) -> None:
    action, made = _action(client, "http://example.test/a", "http://example.test/b")
    client.patch(f"{graph_url(action)}/nodes/{made[1]['id']}", json={"name": "Call 1"})
    _reader(client, action, "Reader", {"url": "http://example.test/${(Call 1).output}"})
    reference = _with_reference(_findings(client, action), "name_ambiguous")
    assert (reference["key"], reference["text"], reference["source_id"]) == (
        "url",
        "${(Call 1).output}",
        None,
    )


def test_a_malformed_reference_is_told_with_its_text(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/${(Call 1).bogus}")
    reference = _with_reference(_findings(client, action), "reference_malformed")
    assert (reference["key"], reference["text"], reference["about"]) == (
        "url",
        "${(Call 1).bogus}",
        "data",
    )


def test_a_node_that_leaves_no_result_is_told_with_the_node_it_names(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a")
    trigger = kind_of(client, action, "trigger")
    text = f"http://example.test/${{node:{trigger['id']}.output}}"
    client.patch(f"{graph_url(action)}/nodes/{made[0]['id']}", json={"config": {"url": text}})
    found = _findings(client, action)
    reference = _with_reference(found, "node_no_result")
    assert reference["text"] == f"${{node:{trigger['id']}.output}}"
    assert reference["source_id"] == trigger["id"]


def test_a_file_of_a_node_that_returns_none_is_told_with_its_reference(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a", "http://example.test/b")
    text = f"${{node:{made[0]['id']}.file:a.txt}}"
    client.patch(
        f"{graph_url(action)}/nodes/{made[1]['id']}", json={"config": {"url": f"http://x/{text}"}}
    )
    reference = _with_reference(_findings(client, action), "node_no_files")
    assert (reference["text"], reference["source_id"]) == (text, made[0]["id"])


def test_a_field_the_answer_format_lost_is_told_with_the_reference_that_reads_it_as_a_list(
    client: TestClient,
) -> None:
    action, made = _action(client, "http://example.test/a")
    agent = node(
        client,
        action,
        "agent",
        name="Pick",
        config={
            "answer_format": [{"name": "paths", "type": "list"}, {"name": "v", "type": "text"}]
        },
    )
    text = f"${{node:{agent['id']}.data.paths.length}}"
    client.patch(
        f"{graph_url(action)}/nodes/{made[0]['id']}",
        json={"config": {"url": f"http://example.test/{text}"}},
    )
    connect(client, action, kind_of(client, action, "trigger"), "out", agent, "in")
    assert [f["code"] for f in _findings(client, action)] == [
        "node_not_before"
    ]  # the field is a list
    client.patch(
        f"{graph_url(action)}/nodes/{agent['id']}",
        json={"config": {"answer_format": [{"name": "other", "type": "list"}]}},
    )
    reference = _with_reference(_findings(client, action), "not_a_list")
    assert (reference["key"], reference["text"], reference["source_id"]) == (
        "url",
        text,
        agent["id"],
    )


def test_the_reference_of_a_flow_finding_says_it_is_about_the_flow(client: TestClient) -> None:
    action, made = _action(client, "http://example.test/a", "http://example.test/b")
    text = f"${{node:{made[1]['id']}.output}}"
    client.patch(
        f"{graph_url(action)}/nodes/{made[0]['id']}",
        json={"config": {"url": f"http://example.test/{text}"}},
    )
    found = _findings(client, action)
    assert [(f["code"], f["message"][: len("${node:Call 2.output}")]) for f in found] == [
        ("node_not_before", "${node:Call 2.output}")
    ]  # the finding itself is as it was
    assert found[0]["reference"] == {
        "key": "url",
        "text": text,
        "source_id": made[1]["id"],
        "about": "flow",
    }


def test_a_name_that_belongs_to_another_action_is_a_flow_finding_not_a_missing_node(
    client: TestClient,
) -> None:
    other, _ = _action(client, "http://example.test/a")
    client.patch(
        f"{graph_url(other)}/nodes/{_action_node(client, other)['id']}", json={"name": "Elsewhere"}
    )
    action, _ = _action(client, "http://example.test/${(Elsewhere).output}")
    found = _findings(client, action)
    assert [f["code"] for f in found] == ["node_elsewhere"]
    assert found[0]["reference"]["about"] == "flow"
    assert found[0]["reference"]["text"] == "${(Elsewhere).output}"


def _action_node(client: TestClient, action: dict[str, Any]) -> dict[str, Any]:
    nodes = client.get(graph_url(action)).json()["nodes"]
    return next(n for n in nodes if n["kind"] == "http")


def test_a_finding_that_is_about_no_reference_has_none(client: TestClient) -> None:
    action, _ = _action(client, "http://example.test/a")
    node(client, action, "split_list", name="Split", config={"source": ""})
    found = _findings(client, action)
    assert [(f["code"], f["reference"]) for f in found] == [("list_source_empty", None)]


def test_the_same_reference_in_two_settings_is_still_one_finding(client: TestClient) -> None:
    gone = str(uuid.uuid4())
    text = f"${{node:{gone}.output}}"
    action, _ = _action(client, f"http://example.test/{text}")
    _reader(client, action, "Twice", {"url": f"http://x/{text}", "body": f"{text} again {text}"})
    found = [f for f in _findings(client, action) if f["code"] == "node_missing"]
    assert [f["node_name"] for f in found] == ["Call 1", "Twice"]  # one for each node, as before


def test_a_check_for_references_leaves_out_the_findings_that_are_about_none(
    client: TestClient,
) -> None:
    action, made = _action(client, "http://example.test/${card.nothing}")
    node(client, action, "split_list", name="Split", config={"source": ""})
    everything = client.get(f"/api/actions/{action['id']}/check").json()
    only = client.get(f"/api/actions/{action['id']}/check", params={"scope": "references"}).json()
    assert [f["code"] for f in everything["findings"]] == [
        "card_field_missing",
        "list_source_empty",
    ]
    assert [f["code"] for f in only["findings"]] == ["card_field_missing"]
    assert (only["errors"], only["warnings"]) == (1, 0)
    assert made
    refused = client.get(f"/api/actions/{action['id']}/check", params={"scope": "nonsense"})
    assert refused.status_code == 422


# ── the references of a pipeline (ADR-169) ───────────────────────────


def _references(client: TestClient, pipeline: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(f"/api/pipelines/{pipeline['id']}/check", params={"scope": "references"})
    assert response.status_code == 200, response.text
    found = response.json()["findings"]
    assert isinstance(found, list)
    return found


def _read(client: TestClient, pipeline: dict[str, Any], reader: dict[str, Any], text: str) -> None:
    response = client.patch(
        f"{graph_url(pipeline)}/nodes/{reader['id']}",
        json={"config": {"input_values": {"who": text}}},
    )
    assert response.status_code == 200, response.text


def test_the_references_of_a_pipeline_name_an_output_the_action_does_not_declare(
    client: TestClient,
) -> None:
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline, placed = _stage_with(client, definition, [{"who": "Ann"}, {"who": "Bob"}])
    text = f"${{node:{placed[0]['id']}.data.nothing}}"
    _read(client, pipeline, placed[1], text)
    found = _references(client, pipeline)
    assert [(f["level"], f["code"], f["node_id"]) for f in found] == [
        ("error", "output_missing", placed[1]["id"])
    ]
    assert found[0]["reference"] == {
        "key": "input_values",
        "text": text,
        "source_id": placed[0]["id"],
        "about": "data",
    }
    assert "has no output 'nothing' (its outputs: count, greeting)" in found[0]["message"]


def test_the_references_of_a_pipeline_say_that_an_action_without_outputs_has_none_to_read(
    client: TestClient,
) -> None:
    only_inputs = _greeting_action(client, INPUTS, None, fields="greeting = x")
    pipeline, placed = _stage_with(client, only_inputs, [{"who": "Ann"}, {"who": "Bob"}])
    text = f"${{node:{placed[0]['id']}.data.greeting}}"
    _read(client, pipeline, placed[1], text)
    found = _references(client, pipeline)
    assert [(f["code"], f["reference"]["source_id"]) for f in found] == [
        ("output_missing", placed[0]["id"])
    ]
    assert "declares no outputs, so it has no data 'greeting'" in found[0]["message"]


def test_the_references_of_a_pipeline_say_that_an_action_with_no_contract_leaves_no_result(
    client: TestClient,
) -> None:
    plain = _greeting_action(client, None, None, fields="greeting = plain")
    pipeline, placed = _stage_with(client, plain, [{}, {}])
    text = f"${{node:{placed[0]['id']}.data.greeting}}"
    _read(client, pipeline, placed[1], text)
    found = _references(client, pipeline)
    # the mapped 'who' is also unknown to that action, but that is no finding about a reference
    assert [(f["code"], f["reference"]["text"], f["reference"]["about"]) for f in found] == [
        ("placement_no_contract", text, "data")
    ]
    assert "declares no inputs or outputs" in found[0]["message"]


def test_a_reference_to_an_action_of_a_later_stage_is_about_the_flow_only_when_the_output_exists(
    client: TestClient,
) -> None:
    """An optional input that reads a node that has not run yet takes its default (ADR-171) and the check is as before: the order is a
    finding about the flow, which the Mapping tab leaves out, and the data the reference names is judged on its own."""
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline = build_pipeline(client, stages=2)
    (_, first), (_, second) = pipeline["stages"]
    for placed in (first, second):
        client.patch(
            f"{graph_url(pipeline)}/nodes/{placed['id']}",
            json={"definition_id": definition["id"], "config": {"input_values": {"who": "x"}}},
        ).raise_for_status()
    _read(client, pipeline, first, f"${{node:{second['id']}.data.greeting}}")
    found = _references(client, pipeline)
    assert [(f["code"], f["reference"]["about"], f["node_id"]) for f in found] == [
        ("node_not_before", "flow", first["id"])
    ]
    _read(client, pipeline, first, f"${{node:{second['id']}.data.nothing}}")
    again = _references(client, pipeline)
    assert [(f["code"], f["reference"]["about"]) for f in again] == [
        ("output_missing", "data"),
        ("node_not_before", "flow"),
    ]


def test_the_references_of_a_pipeline_leave_out_what_is_about_no_reference(
    client: TestClient,
) -> None:
    definition = _greeting_action(client, INPUTS, OUTPUTS)
    pipeline, _ = _stage_with(client, definition, [{"times": "3", "other": "x"}])
    assert "input_not_given" in _codes(_findings(client, pipeline, "pipelines"))
    assert _references(client, pipeline) == []


# ── an If or a Switch between the actions of a stage (ADR-168) ───────


def _branch_findings(routed: Routed) -> list[tuple[str, str, str, str]]:
    found = _findings(routed.client, routed.pipeline, "pipelines")
    return [(f["level"], f["code"], f["node_name"], f["message"]) for f in found]


def test_a_wired_if_between_two_actions_has_no_findings(client: TestClient) -> None:
    routed = _routed(client)
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    assert _branch_findings(routed) == []


def test_a_port_the_run_leaves_by_and_that_has_no_connection_is_a_warning_that_names_it(
    client: TestClient,
) -> None:
    routed = _routed(client)
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")
    assert _branch_findings(routed) == [
        (
            "warning",
            "branch_port_unconnected",
            "Decide",
            "the port 'Not pass' of 'Decide' has no connection: a run that leaves there ends as failed",
        )
    ]


def test_a_switch_is_told_for_each_used_rule_and_its_else_and_for_nothing_else(
    client: TestClient,
) -> None:
    routed = _routed(client)
    routed.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", routed.reference(), "equals", "gold"),
            switch_rule("", routed.reference(), "equals", "silver"),
            fallback="else",
        ),
    )
    routed.lead("case_2", "Silver")
    assert [(code, text.split("'")[1]) for _, code, _, text in _branch_findings(routed)] == [
        ("branch_port_unconnected", "Case 1 (Gold)"),
        ("branch_port_unconnected", "Else"),
    ]
    other = _routed(client)
    other.add_branch(
        "switch",
        switch_config(switch_rule("Gold", other.reference(), "equals", "gold"), fallback="none"),
    )
    other.lead("case_1", "Gold")
    assert _branch_findings(other) == [], "with the fallback None no run leaves by Else"


def test_a_branch_node_no_line_from_the_first_action_reaches_is_a_warning(
    client: TestClient,
) -> None:
    routed = _routed(client)
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    stray = node(
        client,
        routed.pipeline,
        "if",
        name="Stray",
        stage_id=routed.stage["id"],
        x=300,
        y=200,
        config=if_config("1", "equals", "1"),
    )
    routed.lead("pass", "D", stray)
    routed.lead("not_pass", "E", stray)
    found = _branch_findings(routed)
    assert found == [
        (
            "warning",
            "branch_unreachable",
            "Stray",
            "'Stray' is not reached: no line from the first action of its stage leads to it",
        )
    ]


def test_the_check_of_an_if_reads_the_result_of_the_action_before_it_like_any_reference(
    client: TestClient,
) -> None:
    routed = _routed(client)
    routed.add_branch("if", if_config("${node:" + routed.first["id"] + ".data.nothing}"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    assert [(level, code) for level, code, _, _ in _branch_findings(routed)] == [
        ("error", "output_missing")
    ]
    bare = build_pipeline(client, stages=1)
    plain = Routed(client, bare)
    plain.add_branch("if", if_config(plain.reference(), "equals", "urgent"))
    plain.lead("pass", "B")
    plain.lead("not_pass", "C")
    assert [(level, code) for level, code, _, _ in _branch_findings(plain)] == [
        ("error", "placement_no_contract")
    ]


def test_an_if_of_an_action_definition_is_not_judged_by_its_wiring(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Loose")
    node(client, action, "if", name="Alone", config=if_config("1", "equals", "1"))
    assert _findings(client, action) == []


# ── an If or a Switch between the stages (ADR-168) ───────────────────


def _lined_findings(client: TestClient, pipeline: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [
        (f["level"], f["code"], f["node_name"]) for f in _findings(client, pipeline, "pipelines")
    ]


def _check_notes(client: TestClient, pipeline: dict[str, Any]) -> list[str]:
    return client.get(f"/api/pipelines/{pipeline['id']}/check").json()["notes"]  # type: ignore[no-any-return]


def test_a_wired_if_between_two_stages_has_no_findings_and_no_notes(client: TestClient) -> None:
    lined = _lined_if(client, "urgent")
    assert _lined_findings(client, lined.pipeline) == []
    assert _check_notes(client, lined.pipeline) == []


def test_a_port_between_stages_that_has_no_connection_is_a_warning_that_names_it(
    client: TestClient,
) -> None:
    lined = Lined(client)
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    lined.lead("pass", "B")
    found = _findings(client, lined.pipeline, "pipelines")
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        (
            "warning",
            "branch_port_unconnected",
            "the port 'Not pass' of 'Decide' has no connection: a run that leaves there ends as failed",
        )
    ]


def test_a_branch_node_between_stages_that_no_line_from_the_trigger_reaches_is_a_warning(
    client: TestClient,
) -> None:
    lined = _lined_if(client, "urgent")
    stray = node(client, lined.pipeline, "if", name="Stray", config=if_config("1", "equals", "1"))
    connect(client, lined.pipeline, stray, "pass", lined.complete, "in")
    connect(client, lined.pipeline, stray, "not_pass", lined.complete, "in")
    found = _findings(client, lined.pipeline, "pipelines")
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        (
            "warning",
            "branch_unreachable",
            "'Stray' is not reached: no line from the trigger leads to it",
        )
    ]


def test_a_stage_or_a_pipeline_node_that_no_line_from_the_trigger_reaches_is_a_warning(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1)
    assert _lined_findings(client, pipeline) == []
    node(client, pipeline, "stage", name="Lonely")
    node(client, pipeline, "pipeline", name="Called")
    found = _findings(client, pipeline, "pipelines")
    assert sorted((f["code"], f["node_name"]) for f in found) == [
        ("stage_unreachable", "Called"),
        ("stage_unreachable", "Lonely"),
    ]
    assert found[0]["message"].endswith(
        "is not part of the pipeline: no line from the trigger leads to it"
    )


def test_two_branches_that_lead_to_the_same_stage_are_a_warning_and_the_complete_is_exempt(
    client: TestClient,
) -> None:
    lined = _lined_if(client, "urgent")
    assert _lined_findings(client, lined.pipeline) == [], "both stages end at the Complete: fine"
    joined = lined.stage("Joined")
    connect(client, lined.pipeline, lined.stages["B"], "end", joined, "start")
    connect(client, lined.pipeline, lined.stages["C"], "end", joined, "start")
    found = _findings(client, lined.pipeline, "pipelines")
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("warning", "branch_merge", "Stage Joined")
    ]
    assert "Stage B" in found[0]["message"] and "Stage C" in found[0]["message"]
    assert "the stage runs once" in found[0]["message"]


def test_both_outputs_of_one_branch_node_to_one_stage_are_a_merge(client: TestClient) -> None:
    lined = Lined(client)
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    joined = lined.stage("Joined")
    connect(client, lined.pipeline, lined.branch, "pass", joined, "start")
    connect(client, lined.pipeline, lined.branch, "not_pass", joined, "start")
    assert _lined_findings(client, lined.pipeline) == [("warning", "branch_merge", "Stage Joined")]


def test_a_loop_through_a_branch_node_is_a_note_of_the_check_and_no_finding(
    client: TestClient,
) -> None:
    lapping = _lapping(client)
    assert _lined_findings(client, lapping.pipeline) == []
    (note,) = _check_notes(client, lapping.pipeline)
    assert note == (
        "The line leads from 'Lap' back to 'Enough': a loop. It is valid; the step limit "
        "(Settings > Personal > Execution) ends one that does not end"
    )


def test_a_connection_back_that_no_branch_node_decides_is_no_loop_of_the_check(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=2)
    connect(client, pipeline, pipeline["stages"][1][0], "end", pipeline["stages"][0][0], "start")
    assert _lined_findings(client, pipeline) == []
    assert _check_notes(client, pipeline) == []


# ── a Timer in a pipeline (ADR-168) ──────────────────────────────────


def test_a_timer_in_a_stage_and_between_the_stages_has_no_findings_and_no_notes(
    client: TestClient,
) -> None:
    waiting = Waiting(client)
    assert _lined_findings(client, waiting.pipeline) == []
    assert _check_notes(client, waiting.pipeline) == []


def test_the_output_of_a_timer_that_has_no_connection_is_an_open_end_and_no_finding(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=2)
    (first, action), _ = pipeline["stages"]
    inside = _timer(client, pipeline, "Inside", 1, stage_id=first["id"], x=220, y=48)
    connect(client, pipeline, action, "pass", inside, "in")  # Inside has no connection
    assert _lined_findings(client, pipeline) == []
    lined = Lined(client)
    connect(
        client,
        lined.pipeline,
        lined.before,
        "end",
        _timer(client, lined.pipeline, "On the line", 1),
        "in",
    )
    assert _lined_findings(client, lined.pipeline) == []


def test_a_timer_no_line_leads_to_is_a_warning_in_a_stage_and_on_the_line(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1)
    ((stage, _),) = pipeline["stages"]
    _timer(client, pipeline, "Inside", 1, stage_id=stage["id"], x=220, y=48)
    _timer(client, pipeline, "On the line", 1, x=400, y=40)
    assert sorted(_lined_findings(client, pipeline)) == [
        ("warning", "branch_unreachable", "Inside"),
        ("warning", "branch_unreachable", "On the line"),
    ]


def test_a_way_round_through_a_timer_alone_is_no_loop_of_the_check(client: TestClient) -> None:
    pipeline = _timer_loop(client)
    assert _lined_findings(client, pipeline) == []
    assert _check_notes(client, pipeline) == []


# ── what a place where a guard is attached maps (ADR-177 §5.4) ───────


def _guarded(
    client: TestClient, scope: str = "node", **values: str
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """An action Call 1 -> Call 2 that holds a published guard "Logic health" whose action "Logic Health Guard" declares ``history``
    (required) and ``rounds`` (default 5), attached to Call 1 (``node``) or to the whole action (``definition``) with ``values``."""
    from tests.test_guard_attachment_inputs import _attach, _guard, _guard_action

    holder, made = _action(client, "http://example.test/a", "http://example.test/b")
    action = _guard_action(client)
    guard = _guard(client, action)
    place = _attach(
        client,
        guard,
        holder,
        scope,
        made[0]["id"] if scope == "node" else None,
        input_values=values,
    )
    assert place.status_code == 201, place.text
    return holder, made, action, place.json()


def _guard_findings(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in found if f["code"].startswith("guard_") or "guard '" in f["message"]]


def test_a_required_input_a_place_leaves_without_a_value_is_a_warning_that_names_the_guard(
    client: TestClient,
) -> None:
    holder, made, _judge, _place = _guarded(client, rounds="4")
    found = _guard_findings(_findings(client, holder))
    assert [(f["level"], f["code"], f["node_id"], f["reference"]) for f in found] == [
        ("warning", "guard_input_not_given", made[0]["id"], None)
    ]
    assert found[0]["message"] == (
        "the guard 'Logic health' runs 'Logic Health Guard', which needs the input 'history' (required), and it has no value here: "
        "when the guard fires, its action fails and the guard's fallback is done"
    )


def test_a_value_for_an_input_the_action_no_longer_declares_is_a_warning(
    client: TestClient,
) -> None:
    holder, _made, action, _place = _guarded(client, history="the record", rounds="4")
    assert _guard_findings(_findings(client, holder)) == []
    # the guard's action (never published, so its draft runs) no longer declares rounds
    trigger = kind_of(client, action, "trigger")
    changed = client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "history", "type": "text", "required": True}]}},
    )
    assert changed.status_code == 200, changed.text
    found = _guard_findings(_findings(client, holder))
    assert [(f["level"], f["code"]) for f in found] == [("warning", "guard_input_unknown")]
    assert found[0]["message"] == (
        "the guard 'Logic health' gives a value to 'rounds', which its action 'Logic Health Guard' does not declare "
        "(its inputs: history): the value is not used"
    )


def test_values_of_a_guard_that_no_longer_runs_an_action_are_a_warning(
    client: TestClient,
) -> None:
    holder, _made, _judge, place = _guarded(client, history="the record")
    changed = client.patch(f"/api/guards/{place['guard_id']}", json={"consequence": "pause"})
    assert changed.status_code == 200, changed.text
    # the draft is not what runs: until it is published, the places map the action of the published version
    assert _guard_findings(_findings(client, holder)) == []
    published = client.post(f"/api/guards/{place['guard_id']}/publish")
    assert published.status_code == 200, published.text
    # the publication itself said so: the place gives a value the guard (now without an action) does not take
    assert [f["code"] for f in published.json()["findings"]] == ["contract_input_removed"]
    found = _guard_findings(_findings(client, holder))
    assert [(f["level"], f["code"]) for f in found] == [("warning", "guard_inputs_unused")]
    assert found[0]["message"] == (
        "the guard 'Logic health' gives values to 'history', but it runs no action that takes inputs: the values are not used"
    )


def test_a_broken_reference_in_a_guard_input_is_an_error_with_the_guard_and_its_place(
    client: TestClient,
) -> None:
    holder, made, _judge, place = _guarded(client, history="${node:Nobody.output}")
    found = _guard_findings(_findings(client, holder))
    assert [(f["level"], f["code"], f["node_id"], f["node_name"]) for f in found] == [
        ("error", "reference_unknown_node", made[0]["id"], "Call 1")
    ]
    assert found[0]["message"] == (
        "guard 'Logic health', input 'history': ${node:Nobody.output}: no node of this graph is called 'Nobody' "
        "(a node is written by the name its card shows, with its number when the name is shared)"
    )
    assert found[0]["reference"] == {
        "key": f"guard:{place['id']}",
        "text": "${node:Nobody.output}",
        "source_id": None,
        "about": "data",
    }
    # the check for references says it too (ADR-164)
    only = client.get(f"/api/actions/{holder['id']}/check", params={"scope": "references"}).json()
    assert [f["code"] for f in _guard_findings(only["findings"])] == ["reference_unknown_node"]
    # a switched-off place does not watch the next run: nothing to say about it
    off = client.put(f"/api/guard-attachments/{place['id']}/enabled", json={"enabled": False})
    assert off.status_code == 200, off.text
    assert _guard_findings(_findings(client, holder)) == []


def test_a_guard_on_a_node_reads_like_that_node_and_a_guard_on_the_action_judges_no_order(
    client: TestClient,
) -> None:
    holder, made, _judge, _place = _guarded(client, history="${node:Call 2.output}")
    found = _guard_findings(_findings(client, holder))
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("warning", "node_not_before", "Call 1")
    ]
    assert found[0]["message"].startswith(
        "guard 'Logic health', input 'history': ${node:Call 2.output}: 'Call 2' is not in front of this node"
    )
    on_action, _, _, _ = _guarded(client, "definition", history="${node:Call 2.output}")
    assert _guard_findings(_findings(client, on_action)) == []
    assert made


def test_a_guard_on_a_stage_is_checked_in_the_pipeline_and_a_draft_dry_run_names_it(
    client: TestClient,
) -> None:
    from tests.test_guard_attachment_inputs import _attach, _guard, _guard_action

    pipeline = build_pipeline(client, stages=1, name="Release")
    stage, _placement = pipeline["stages"][0]
    guard = _guard(client, _guard_action(client))
    placed = _attach(
        client,
        guard,
        pipeline,
        "stage",
        stage["id"],
        input_values={"history": "${node:Nobody.output}"},
    )
    assert placed.status_code == 201, placed.text
    found = _guard_findings(_findings(client, pipeline, "pipelines"))
    assert [(f["level"], f["code"], f["node_id"], f["node_name"]) for f in found] == [
        ("error", "reference_unknown_node", stage["id"], "Stage 1")
    ]
    # publishing the pipeline asks for acknowledge, as for any finding
    refused = client.post(f"/api/pipelines/{pipeline['id']}/publish")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "findings"
    assert "reference_unknown_node" in [
        f["code"] for f in _guard_findings(refused.json()["findings"])
    ]
    # a dry run of the draft refuses to start, and says which guard
    problems = client.post(
        f"/api/graphs/{pipeline['id']}/dry-run/check", json={"version": "draft"}
    ).json()["problems"]
    assert (
        "Stage 1: guard 'Logic health', input 'history': ${node:Nobody.output}: no node of this graph is called "
        "'Nobody' (a node is written by the name its card shows, with its number when the name is shared)"
        in problems
    ), problems
    accepted = client.post(f"/api/pipelines/{pipeline['id']}/publish", json={"acknowledge": True})
    assert accepted.status_code == 200, accepted.text


def _external_agent_node(
    client: TestClient, action: dict[str, Any], **overrides: Any
) -> dict[str, Any]:
    """A published keyless OpenCode agent that declares the input ``work_branch``, and a node of it in the action (the node's own settings in ``overrides``)."""
    agent = make_agent(
        client,
        name=f"Ext {uuid.uuid4().hex[:6]}",
        runtime="opencode",
        ext_provider="opencode",
        model="opencode/deepseek-v4.1-flash-free",
        push=False,
        user_prompt="Work on ${input.work_branch}",
        inputs=[{"name": "work_branch"}],
    )
    item = node(
        client,
        action,
        "agent",
        name="Coder",
        config={"agent_id": agent["id"], **overrides},
    )
    connect(client, action, kind_of(client, action, "trigger"), "out", item, "in")
    return item


def test_a_node_may_take_the_run_s_repo_base_branch_and_target_from_an_input_its_agent_declares(
    client: TestClient,
) -> None:
    action, _ = _action(client, "http://example.test/a")
    _external_agent_node(
        client,
        action,
        repo="${input.work_branch}",
        base="${input.work_branch}",
        branch="${input.work_branch}",
        target="${input.work_branch}",
    )
    assert [f for f in _findings(client, action) if f["code"] == "input_missing"] == []


def test_an_input_the_agent_does_not_declare_is_still_an_error_in_a_setting_of_its_node(
    client: TestClient,
) -> None:
    action, _ = _action(client, "http://example.test/a")
    _external_agent_node(client, action, branch="${input.other}")
    found = [f for f in _findings(client, action) if f["code"] == "input_missing"]
    assert [f["message"].split(":")[0] for f in found] == ["${input.other}"]


def test_the_input_of_an_agent_is_no_input_of_the_pipeline_in_the_mapping_of_the_node(
    client: TestClient,
) -> None:
    """The mapping gives the agent values of the Trigger: there ``${input.NAME}`` names an input of this graph, not the agent's own."""
    action, _ = _action(client, "http://example.test/a")
    _external_agent_node(client, action, inputs="work_branch = ${input.work_branch}")
    found = [f for f in _findings(client, action) if f["code"] == "input_missing"]
    assert [f["message"].split(":")[0] for f in found] == ["${input.work_branch}"]
