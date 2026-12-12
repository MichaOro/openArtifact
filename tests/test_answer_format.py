"""The answer format of an agent: the final answer as a checked document, one repair (ADR-085)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.agents import answer_format
from openartifact.agents.client import Completion
from openartifact.agents.resolve import ProviderInfo, freeze
from openartifact.agents.runtime import run_node
from openartifact.agents.schemas import AgentConfig, InputSpec
from openartifact.agents.tools import Tool, Toolbox
from openartifact.graph import field_schema
from tests.agent_support import make_agent
from tests.helpers import graph_url
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import OK, VIEW, Scripted, _frozen
from tests.test_agents_api import _agent_node, api  # noqa: F401 (the fixture of the API tests)

REVIEW = [
    {"name": "passed", "type": "boolean", "required": True, "description": "Did it pass?"},
    {"name": "reasons", "type": "list", "required": False, "description": ""},
    {
        "name": "verdict",
        "type": "choice",
        "required": False,
        "description": "",
        "choices": ["ship", "fix"],
    },
]
GOOD = '{"passed": true, "reasons": ["clear", "short"], "verdict": "ship"}'
BAD = '{"reasons": ["clear"], "verdict": "maybe", "extra": 1}'


def _report(arguments: str, call_id: str = "r1") -> Completion:
    return _asks((call_id, "report_result", arguments))


async def _run(script: Scripted, frozen: dict[str, Any] | None = None, tools: Any = None) -> Any:
    return await run_node(
        frozen or _frozen(answer_format=REVIEW),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=tools or _box(),
    )


async def test_a_valid_report_is_the_answer_at_once_and_its_fields_are_the_data() -> None:
    script = Scripted(_report(GOOD))
    result = await _run(script)
    assert (
        result.outcome == "pass" and len(script.calls) == 1
    )  # no further request after the answer
    assert result.data["passed"] is True
    assert result.data["reasons"] == ["clear", "short"]
    assert result.data["verdict"] == "ship"
    assert result.data["repaired"] is False and result.data["answer_calls"] == 1
    assert json.loads(result.output) == {
        "passed": True,
        "reasons": ["clear", "short"],
        "verdict": "ship",
    }
    # the model was told the one tool, with exactly the fields as parameters
    (tool,) = script.calls[0]["tools"]
    assert tool["function"]["name"] == "report_result"
    assert tool["function"]["parameters"] == field_schema.json_schema(REVIEW)
    assert result.detail["answer"]["document"]["passed"] is True


async def test_the_report_is_accepted_in_a_dry_run_because_it_changes_nothing_outside_the_run() -> (
    None
):
    """A dry run does not run a tool that changes something (ADR-086); the answer stays in the run, so the report tool is run."""
    sink = answer_format.AnswerSink()
    box = Toolbox([], dry_run=True)
    name = box.add(answer_format.report_tool(field_schema.normalise(REVIEW, None, ()), sink))
    record = await box.call_within("r1", name, GOOD, 5)
    assert record.result == answer_format.ACCEPTED and not record.error
    assert sink.document is not None and sink.document["passed"] is True


async def test_a_report_that_does_not_fit_gets_the_reasons_and_one_repair() -> None:
    script = Scripted(_report(BAD), _report(GOOD, "r2"))
    result = await _run(script)
    assert result.outcome == "pass" and len(script.calls) == 2
    assert result.data["repaired"] is True and result.data["answer_calls"] == 2
    told = script.calls[1]["messages"][-1]
    assert told["role"] == "tool"
    assert told["content"].startswith("Error: the answer was not accepted:")
    for problem in (
        "'passed' is required",
        "'verdict' must be one of: ship, fix",
        "unknown field 'extra'",
    ):
        assert problem in told["content"]  # all problems at once
    assert "corrected once" in (result.reason or "")
    refused = result.detail["answer"]["refused"]
    assert len(refused) == 1 and "'passed' is required" in refused[0]
    calls = [c for t in result.detail["turns"] for c in t["tool_calls"]]
    assert [c["error"] for c in calls] == [True, False]  # both attempts stay in the step


LISTS = [
    {"name": "human", "type": "list", "required": True, "description": ""},
    {"name": "autonomous", "type": "list", "required": True, "description": ""},
]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ('["a", "b"]', ["a", "b"]),  # a JSON list inside a text
        ("a\n\nb\n", ["a", "b"]),  # one entry per line
        (["a", "b"], ["a", "b"]),  # a real list stays as it is
        ("[]", []),
    ],
)
async def test_a_list_that_comes_as_a_text_is_read_as_a_list(
    given: Any, expected: list[str]
) -> None:
    arguments = json.dumps({"human": given, "autonomous": ["x"]})
    script = Scripted(_report(arguments))
    result = await _run(script, _frozen(answer_format=LISTS))
    assert result.outcome == "pass" and len(script.calls) == 1  # no repair was needed
    assert result.data["human"] == expected and result.data["autonomous"] == ["x"]
    assert result.data["repaired"] is False


async def test_a_text_that_is_no_list_is_still_refused_and_a_text_field_is_never_turned_into_one() -> (
    None
):
    broken = _report('{"human": "[\\"a\\", ", "autonomous": ["x"]}')
    script = Scripted(broken, _report('{"human": ["a"], "autonomous": ["x"]}', "r2"))
    result = await _run(script, _frozen(answer_format=LISTS))
    assert result.data["repaired"] is True  # broken JSON is not guessed
    assert (
        "'human' looks like a JSON list but is not valid JSON"
        in script.calls[1]["messages"][-1]["content"]
    )
    plain = [{"name": "note", "type": "text", "required": True, "description": ""}]
    kept = Scripted(_report('{"note": "[1, 2]"}'))
    assert (await _run(kept, _frozen(answer_format=plain))).data["note"] == "[1, 2]"


async def test_a_second_report_that_does_not_fit_fails_the_step_with_the_reasons() -> None:
    script = Scripted(_report(BAD), _report('{"passed": "yes"}', "r2"))
    result = await _run(script)
    assert result.outcome == "fail" and len(script.calls) == 2
    assert "also after one correction" in (result.reason or "")
    assert "'passed' must be true or false" in (result.reason or "")
    assert len(result.detail["answer"]["refused"]) == 2
    assert "passed" not in (result.data or {})


async def test_arguments_that_are_no_json_object_count_as_a_report_that_did_not_fit() -> None:
    script = Scripted(_report("not json"), _report(GOOD, "r2"))
    result = await _run(script)
    assert result.outcome == "pass" and result.data["repaired"] is True
    assert "the arguments are not valid JSON" in script.calls[1]["messages"][-1]["content"]


async def test_a_text_answer_gets_one_reminder_and_then_the_report() -> None:
    script = Scripted(Completion("It passed.", "stop", 3, 1, 4, 200), _report(GOOD))
    result = await _run(script)
    assert result.outcome == "pass" and len(script.calls) == 2
    reminder = script.calls[1]["messages"][-1]
    assert reminder["role"] == "user"
    assert reminder["content"] == answer_format.REMINDER.format(tool="report_result")
    assert script.calls[1]["messages"][-2] == {"role": "assistant", "content": "It passed."}


async def test_a_text_answer_twice_fails_the_step() -> None:
    script = Scripted(
        Completion("It passed.", "stop", 3, 1, 4, 200), Completion("Really.", "stop", 3, 1, 4, 200)
    )
    result = await _run(script)
    assert result.outcome == "fail" and len(script.calls) == 2
    assert "did not report a result" in (result.reason or "")
    assert "report_result" in (result.reason or "")


async def test_other_tools_may_come_first_and_the_report_is_added_to_them() -> None:
    weather = Recorder("Sunny")
    script = Scripted(_asks(("c1", "weather", '{"city": "Bonn"}')), _report(GOOD))
    result = await _run(
        script,
        _with_tools(answer_format=REVIEW),
        _box(Tool("weather", "The weather", WEATHER, weather)),
    )
    assert result.outcome == "pass" and weather.seen == [{"city": "Bonn"}]
    names = [t["function"]["name"] for t in script.calls[0]["tools"]]
    assert names == ["weather", "report_result"]
    assert result.data["passed"] is True


async def test_a_tool_named_like_the_report_tool_keeps_its_name_and_the_report_gets_another() -> (
    None
):
    clash = Recorder("x")
    script = Scripted(_asks(("r1", "report_result_2", GOOD)))
    # an MCP tool may be called report_result too: the report tool is added after it and the loop knows the name it was given
    result = await _run(
        script,
        _with_tools(answer_format=REVIEW),
        _box(Tool("report_result", "Another tool", WEATHER, clash)),
    )
    names = [t["function"]["name"] for t in script.calls[0]["tools"]]
    assert names == ["report_result", "report_result_2"]
    assert result.outcome == "pass" and result.data["passed"] is True
    assert clash.seen == []  # the other tool was not called


async def test_at_the_iteration_limit_the_final_request_offers_the_report_tool_only() -> None:
    weather = Recorder("Sunny")
    script = Scripted(_asks(("c1", "weather", '{"city": "Bonn"}')), _report(GOOD, "r1"))
    frozen = _with_tools(answer_format=REVIEW, max_iterations=1)
    result = await _run(script, frozen, _box(Tool("weather", "The weather", WEATHER, weather)))
    assert result.outcome == "pass" and result.data["passed"] is True
    final = script.calls[1]
    assert [t["function"]["name"] for t in final["tools"]] == ["report_result"]
    assert (
        "Give your final answer now by calling the tool report_result"
        in final["messages"][-1]["content"]
    )
    assert "may be incomplete" in (result.reason or "")


async def test_a_text_at_the_iteration_limit_fails_instead_of_inventing_an_answer() -> None:
    weather = Recorder("Sunny")
    script = Scripted(
        _asks(("c1", "weather", '{"city": "Bonn"}')), Completion("Just text", "stop", 3, 1, 4, 200)
    )
    frozen = _with_tools(answer_format=REVIEW, max_iterations=1)
    result = await _run(script, frozen, _box(Tool("weather", "The weather", WEATHER, weather)))
    assert result.outcome == "fail"
    assert "did not report a result with the tool report_result" in (result.reason or "")


async def test_a_secret_reference_in_a_field_stays_literal_text() -> None:
    fields = [{"name": "note", "type": "text", "required": True, "description": ""}]
    script = Scripted(_report('{"note": "${secret:TOKEN} and ${var.ticket}"}'))
    result = await _run(script, _frozen(answer_format=fields))
    assert result.outcome == "pass"
    assert result.data["note"] == "${secret:TOKEN} and ${var.ticket}"  # never read as a reference


async def test_an_agent_without_an_answer_format_is_unchanged() -> None:
    script = Scripted(OK)
    result = await _run(script, _frozen())
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert "tools" not in script.calls[0]
    assert "answer" not in (result.detail or {})
    assert "repaired" not in (result.data or {})


def _agent_with_format(node_config: dict[str, Any] | None = None) -> dict[str, Any]:
    config = AgentConfig(
        user_prompt="Review ${input.ticket}",
        inputs=[InputSpec(name="ticket", required=True)],
        provider_id="p1",
        model="small",
        answer_format=REVIEW,
    ).model_dump()
    providers = {
        "p1": ProviderInfo(
            "p1",
            "openai_compatible",
            "Local",
            "https://llm.example/v1",
            "LLM_KEY",
            True,
            "small",
            True,
            frozenset({"small"}),
        )
    }
    agent = {"id": "a1", "name": "Reviewer", "active": True, "version": 1, "config": config}
    node = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}", **(node_config or {})}
    return {
        "id": "n1",
        "name": "Review",
        "kind": "agent",
        "config": node,
        "agent": freeze(agent, node, providers),
    }


async def test_the_format_of_the_agent_applies_and_a_node_may_switch_it_off_with_an_empty_list() -> (
    None
):
    script = Scripted(_report(GOOD))
    result = await _run(script, _agent_with_format())
    assert result.outcome == "pass" and result.data["passed"] is True
    script = Scripted(OK)
    result = await _run(script, _agent_with_format({"answer_format": []}))
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert "tools" not in script.calls[0]


async def test_a_node_may_set_a_format_of_its_own_over_the_agents() -> None:
    own = [{"name": "ok", "type": "boolean", "required": True, "description": ""}]
    script = Scripted(_report('{"ok": false}'))
    result = await _run(script, _agent_with_format({"answer_format": own}))
    assert result.outcome == "pass" and result.data["ok"] is False and "passed" not in result.data


def test_a_field_named_like_the_data_of_the_agent_is_refused() -> None:
    with pytest.raises(ValidationError, match="'model' is used by the agent's own data"):
        AgentConfig(answer_format=[{"name": "model", "type": "text", "required": False}])
    with pytest.raises(ValueError, match="'usage' is used by the agent's own data"):
        answer_format.fields_of([{"name": "usage", "type": "text", "required": False}])


def test_the_answer_format_is_part_of_the_draft_and_of_the_published_version(
    api: TestClient,  # noqa: F811
) -> None:
    agent = make_agent(api, answer_format=REVIEW)
    assert agent["draft"]["answer_format"] == field_schema.normalise(REVIEW)
    assert agent["published_number"] == 1
    version = api.get(f"/api/agents/{agent['id']}/versions/1").json()
    assert version["config"]["answer_format"] == field_schema.normalise(REVIEW)
    # no format is the default: an agent from before has none and nothing changes for it
    plain = make_agent(api, name="Plain")
    assert plain["draft"]["answer_format"] == []


def test_a_field_named_like_the_data_of_the_agent_is_refused_by_the_api(
    api: TestClient,  # noqa: F811
) -> None:
    agent = make_agent(api)
    draft = {
        **agent["draft"],
        "answer_format": [{"name": "usage", "type": "text", "required": False}],
    }
    response = api.put(f"/api/agents/{agent['id']}/draft", json=draft)
    assert response.status_code == 422
    assert "'usage' is used by the agent's own data" in response.text


def test_a_node_sets_its_own_answer_format_and_the_same_rules_apply(
    api: TestClient,  # noqa: F811
) -> None:
    agent = make_agent(api)
    action, node = _agent_node(api, agent, "Reviewer", answer_format=REVIEW)
    assert node["config"]["answer_format"] == field_schema.normalise(REVIEW)
    url = f"{graph_url(action)}/nodes/{node['id']}"
    refused = api.patch(
        url,
        json={"config": {"answer_format": [{"name": "model", "type": "text", "required": False}]}},
    )
    assert refused.status_code in (400, 422)
    assert "'model' is used by the agent's own data" in refused.text


def test_publishing_a_changed_answer_format_tells_the_nodes_that_set_their_own(
    api: TestClient,  # noqa: F811
) -> None:
    agent = make_agent(api, answer_format=REVIEW)
    _agent_node(api, agent, "Own format", answer_format=REVIEW[:1])
    _agent_node(api, agent, "Follows")
    api.put(
        f"/api/agents/{agent['id']}/draft", json={**agent["draft"], "answer_format": REVIEW[:2]}
    )
    result = api.post(f"/api/agents/{agent['id']}/publish").json()
    assert result["changed"] == ["answer_format"]
    assert [(u["node_name"], u["overrides"]) for u in result["overriding"]] == [
        ("Own format", ["answer_format"])
    ]


def test_the_check_is_the_one_of_the_hand_over_tool() -> None:
    """One module for both: the answer format neither copies the schema nor its check."""
    assert vars(answer_format)["field_schema"] is field_schema
    fields = field_schema.normalise(REVIEW)
    sink = answer_format.AnswerSink()
    tool = answer_format.report_tool(fields, sink)
    assert tool.parameters == field_schema.json_schema(fields)


# ── long texts: up to the standard length, left in files when the document does not fit ──────────────

LONG_FIELDS = [
    {"name": "title", "type": "text", "required": True, "description": ""},
    {"name": "system_promt", "type": "text", "required": False, "description": ""},
    {"name": "notes", "type": "list", "required": False, "description": ""},
]


def _long(**values: Any) -> Completion:
    return _report(json.dumps({"title": "Prompt", **values}))


async def test_a_text_the_document_holds_stays_in_the_data_and_makes_no_file() -> None:
    script = Scripted(
        _long(system_promt="x" * 9000)
    )  # more than the old limit, less than the size of a document
    result = await _run(script, _frozen(answer_format=LONG_FIELDS))
    assert result.outcome == "pass" and len(script.calls) == 1
    assert result.data["system_promt"] == "x" * 9000
    assert result.files == []


@pytest.mark.parametrize("length", [20_000, 100_000])
async def test_a_text_that_does_not_fit_the_document_is_left_in_a_file_and_the_data_names_it(
    length: int,
) -> None:
    script = Scripted(_long(system_promt="é" * length))
    result = await _run(script, _frozen(answer_format=LONG_FIELDS))
    assert (
        result.outcome == "pass" and len(script.calls) == 1
    )  # no repair: the step does not fail for the length
    assert [(f.path, f.content) for f in result.files] == [("answer_system_promt.md", "é" * length)]
    assert result.data["title"] == "Prompt"
    assert result.data["system_promt"] == {
        "spilled_to_file": "answer_system_promt.md",
        "characters": length,
    }
    (listed,) = result.data["files"]
    assert listed["path"] == "answer_system_promt.md" and listed["size"] == 2 * length
    assert result.detail["files"] == result.data["files"]
    assert "answer_system_promt.md" in (result.reason or "") and "${node:" in (result.reason or "")
    assert (
        json.loads(result.output)["system_promt"] == "é" * length
    )  # the output is the whole answer (ADR-175)
    assert "spilled_to_file" not in result.output


async def test_only_as_many_texts_as_needed_are_left_in_files_the_longest_first() -> None:
    script = Scripted(_long(system_promt="a" * 30_000, notes=["b" * 5000, "c" * 5000]))
    result = await _run(script, _frozen(answer_format=LONG_FIELDS))
    assert result.outcome == "pass"
    assert [f.path for f in result.files] == ["answer_system_promt.md"]
    assert result.data["notes"] == ["b" * 5000, "c" * 5000]  # the rest fits once the longest is out


async def test_a_list_that_does_not_fit_is_left_in_a_file_as_a_json_list() -> None:
    items = ["d" * 6000, "e" * 6000, "f" * 6000]
    script = Scripted(_long(notes=items))
    result = await _run(script, _frozen(answer_format=LONG_FIELDS))
    assert result.outcome == "pass"
    (file,) = result.files
    assert file.path == "answer_notes.json" and json.loads(file.content) == items
    assert result.data["notes"]["spilled_to_file"] == "answer_notes.json"


async def test_a_text_over_the_standard_length_is_refused_with_the_field_and_the_limit() -> None:
    script = Scripted(_long(system_promt="x" * 100_001), _long(system_promt="ok"))
    result = await _run(script, _frozen(answer_format=LONG_FIELDS))
    assert result.outcome == "pass" and result.data["repaired"] is True  # the repair got the reason
    told = script.calls[1]["messages"][-1]["content"]
    assert "'system_promt' is longer than 100000 characters" in told


async def test_a_document_that_stays_too_large_without_its_long_texts_is_refused_with_its_size() -> (
    None
):
    choices = ["v" * 60, "w" * 60]
    fields: list[dict[str, Any]] = [
        {
            "name": f"c{n:02d}",
            "type": "choice",
            "required": True,
            "description": "",
            "choices": choices,
        }
        for n in range(30)
    ]
    sink = answer_format.AnswerSink()
    tool = answer_format.report_tool(fields, sink, limit=1024)
    answer = await tool.run({str(f["name"]): choices[0] for f in fields})
    assert answer.startswith("Error: the answer was not accepted: the document is ")
    assert "more than the limit of 1024 bytes" in answer and sink.document is None
