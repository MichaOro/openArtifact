"""The length of a content text reaches every place of the server (card #646, card #632 WP3a, ADR-178 addendum 3).

Every place that held a content text to 100,000 characters reads the length in effect (``engine/limits.py``): a request the length stored now, a
run the length it froze. For each kind of place: at the default 100,000 characters pass and one more is refused with a sentence that names the
setting; with ``content_max_chars = 150000`` stored, 150,000 pass and one more is refused with the new length. A run that froze 150,000 keeps it
while the setting is lowered, and content stored at 150,000 stays readable and editable as it is after the length is lowered (nothing is cut).
``tests/test_content_standard_limits.py`` keeps its places at the standard length and walks them with the second length too."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Awaitable, Callable, Coroutine, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.agents.external.adapter import AgentTask
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.schemas import AgentConfig
from openartifact.api.assistant_chat import MessageWrite
from openartifact.app import _create_app
from openartifact.comments.schemas import CommentWrite, QuestionWrite
from openartifact.config import Settings
from openartifact.engine import github_runner
from openartifact.engine import limits as size_limits
from openartifact.engine.artifact_runner import checked_text
from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView, check_card
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.limits import CONTENT_SETTING, RunLimits
from openartifact.engine.results import NodeResult
from openartifact.graph import artifact_changes, field_schema
from openartifact.graph.node_types import Setting, SettingError, node_type
from openartifact.models import NodeKind
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.agent_support import FakeLlm, make_agent
from tests.helpers import graph_url, make_task, post, slow_pipeline, wait_for_run
from tests.test_card_source import _asked, _flow, _run, api, llm
from tests.test_execution_nodes import _definition
from tests.test_integration import HEADERS as MCP_TOKEN_HEADERS
from tests.test_integration import TOKEN, _tool

__all__ = ["api", "llm"]

URL = "/api/settings/run-limits"
#: The second length the places are walked with: more than the standard, less than the most (250,000).
RAISED = 150_000
#: How a sentence names the setting that holds the length.
NAMED = f"(the content length, {CONTENT_SETTING})"


def _raise(client: TestClient, length: int = RAISED) -> None:
    answer = client.put(URL, json={"content_max_chars": length})
    assert answer.status_code == 200, answer.text
    assert answer.json()["content_max_chars"] == length


# ── the requests: every model of a request body reads the length stored now ──────────────────────────────────────────


def _card(client: TestClient, text: str) -> Any:
    return client.post("/api/tasks", json={"title": "Long", "body": text})


def _card_update(client: TestClient, text: str) -> Any:
    task = make_task(client)
    return client.patch(f"/api/tasks/{task['id']}", json={"body": text})


def _comment(client: TestClient, text: str) -> Any:
    task = make_task(client)
    return client.post(f"/api/tasks/{task['id']}/comments", json={"body": text})


def _comment_update(client: TestClient, text: str) -> Any:
    task = make_task(client)
    made = post(client, f"/api/tasks/{task['id']}/comments", body="short")
    return client.patch(f"/api/tasks/{task['id']}/comments/{made['id']}", json={"body": text})


def _prompt(client: TestClient, text: str) -> Any:
    return client.post("/api/agents", json={"name": "Long", "draft": {"user_prompt": text}})


def _field_value(client: TestClient, text: str) -> Any:
    fields = client.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "notes", "label": "Notes", "kind": "text"}]},
    )
    assert fields.status_code == 200, fields.text
    return client.post("/api/tasks", json={"title": "Long", "fields": {"notes": text}})


def _syntax(client: TestClient, text: str) -> Any:
    return client.post("/api/node-types/syntax-check", json={"language": "python", "text": text})


REQUESTS: dict[str, Callable[[TestClient, str], Any]] = {
    "the body of a new card": _card,
    "the body of a card changed": _card_update,
    "a comment": _comment,
    "a comment changed": _comment_update,
    "the prompt of an agent": _prompt,
    "a text field of an artifact": _field_value,
    "the code of a syntax check": _syntax,
}


@pytest.mark.parametrize("place", list(REQUESTS))
def test_a_request_takes_the_content_length_and_refuses_one_more_naming_the_setting(
    client: TestClient, place: str
) -> None:
    write = REQUESTS[place]
    taken = write(client, "x" * BODY_MAX_LENGTH)
    assert taken.status_code in (200, 201), taken.text
    refused = write(client, "x" * (BODY_MAX_LENGTH + 1))
    assert refused.status_code == 422, refused.text
    assert (
        f"at most {BODY_MAX_LENGTH} characters" in refused.text and CONTENT_SETTING in refused.text
    )


@pytest.mark.parametrize("place", list(REQUESTS))
def test_a_request_takes_the_raised_length_stored_now_and_refuses_one_more(
    client: TestClient, place: str
) -> None:
    write = REQUESTS[place]
    _raise(client)
    taken = write(client, "x" * RAISED)
    assert taken.status_code in (200, 201), taken.text
    refused = write(client, "x" * (RAISED + 1))
    assert refused.status_code == 422, refused.text
    assert f"at most {RAISED} characters" in refused.text and CONTENT_SETTING in refused.text


def test_what_a_request_stored_at_the_raised_length_is_read_back_whole(client: TestClient) -> None:
    _raise(client)
    long = "ä" * RAISED
    task = post(client, "/api/tasks", title="Long", body=long)
    post(client, f"/api/tasks/{task['id']}/comments", body=long)
    assert client.get(f"/api/tasks/{task['id']}").json()["body"] == long
    (comment,) = client.get(f"/api/tasks/{task['id']}/comments").json()
    assert comment["body"] == long


@pytest.mark.parametrize(
    "model",
    [
        lambda text: MessageWrite(message=text),
        lambda text: QuestionWrite(text=text),
        lambda text: CommentWrite(body=text),
        lambda text: AgentConfig(system_prompt=text),
        lambda text: AgentConfig.model_validate(
            {"inputs": [{"name": "b", "type": "string", "default": text}]}
        ),
    ],
    ids=[
        "a message to the assistant",
        "an answer",
        "a comment",
        "a system prompt",
        "the default of an input",
    ],
)
def test_a_model_of_a_request_reads_the_length_in_effect(model: Callable[[str], Any]) -> None:
    model("x" * BODY_MAX_LENGTH)
    with pytest.raises(ValidationError, match=rf"at most {BODY_MAX_LENGTH} characters"):
        model("x" * (BODY_MAX_LENGTH + 1))
    with size_limits.frozen(RunLimits(content_max_chars=RAISED)):
        model("x" * RAISED)
        with pytest.raises(ValidationError, match=rf"at most {RAISED} characters"):
            model("x" * (RAISED + 1))


def test_the_assistant_window_is_told_the_length_stored_now(client: TestClient) -> None:
    options = client.get("/api/settings/assistant/options")
    assert options.status_code == 200, options.text
    assert options.json()["message_max"] == BODY_MAX_LENGTH
    _raise(client)
    assert client.get("/api/settings/assistant/options").json()["message_max"] == RAISED


def test_the_openapi_states_the_most_the_setting_allows_not_a_fixed_length(
    client: TestClient,
) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    body = schema["CommentWrite"]["properties"]["body"]
    assert body["maxLength"] == size_limits.CONTENT_MAX_CHARS_MAX
    assert (
        "content length in effect" in body["description"] and CONTENT_SETTING in body["description"]
    )


# ── the MCP server ─────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def mcp(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with the token of the MCP tests (``tests/test_integration.py``)."""
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=MCP_TOKEN_HEADERS) as client:
        yield client


def test_an_mcp_comment_takes_the_length_stored_now(mcp: TestClient) -> None:
    api = mcp
    task = post(api, "/api/tasks", title="Long")
    refused = _tool(
        api, "add_comment", artifact=str(task["number"]), text="x" * (BODY_MAX_LENGTH + 1)
    )
    assert refused.get("isError") and f"at most {BODY_MAX_LENGTH} characters" in json.dumps(refused)
    assert CONTENT_SETTING in json.dumps(refused)
    _raise(api)
    taken = _tool(api, "add_comment", artifact=str(task["number"]), text="x" * RAISED)
    assert not taken.get("isError"), taken
    refused = _tool(api, "add_comment", artifact=str(task["number"]), text="x" * (RAISED + 1))
    assert refused.get("isError") and f"at most {RAISED} characters" in json.dumps(refused)


# ── the settings of nodes ────────────────────────────────────────────────────────────────────────────────────────


def _described(client: TestClient, kind: str) -> dict[str, dict[str, Any]]:
    found = {t["kind"]: t for t in client.get("/api/node-types").json()}
    return {s["key"]: s for s in found[kind]["settings"]}


def test_the_editor_is_told_the_content_length_stored_now(client: TestClient) -> None:
    assert _described(client, "code")["code"]["max_length"] == BODY_MAX_LENGTH
    _raise(client)
    assert _described(client, "code")["code"]["max_length"] == RAISED
    assert _described(client, "agent")["user_prompt"]["max_length"] == RAISED
    artifact = _described(client, "artifact")
    assert (artifact["chars"]["maximum"], artifact["chars"]["default"]) == (RAISED, RAISED)
    assert _described(client, "http_tool")["max_chars"]["maximum"] == RAISED
    assert (
        _described(client, "http_tool")["max_chars"]["default"] == 12000
    )  # a part of a page, not the content length


def test_a_node_setting_is_checked_against_the_content_length_stored_now(
    client: TestClient,
) -> None:
    action = _definition(client, "code")
    url = f"{graph_url(action)}/nodes/{action['node']['id']}"
    refused = client.patch(url, json={"config": {"code": "x" * (BODY_MAX_LENGTH + 1)}})
    assert refused.status_code == 422
    assert f"'code' is too long: at most {BODY_MAX_LENGTH} characters {NAMED}" in refused.text
    _raise(client)
    taken = client.patch(url, json={"config": {"code": "x" * RAISED}})
    assert taken.status_code == 200, taken.text
    refused = client.patch(url, json={"config": {"code": "x" * (RAISED + 1)}})
    assert refused.status_code == 422 and f"at most {RAISED} characters" in refused.text


def test_a_label_setting_keeps_its_own_short_length() -> None:
    """A one-line text that names nothing is a label of 2,000 characters, not content: the length does not move it."""
    setting = Setting(key="title", label="Title", type="text")
    with (
        size_limits.frozen(RunLimits(content_max_chars=RAISED)),
        pytest.raises(SettingError, match=r"^'title' is too long$"),
    ):
        setting.validate("x" * 2001)


def test_a_mapped_input_value_takes_the_length_in_effect() -> None:
    mapping = next(s for s in node_type(NodeKind.ACTION).settings if s.key == "input_values")
    with pytest.raises(SettingError, match=rf"a text of at most {BODY_MAX_LENGTH} characters"):
        mapping.validate({"text": "x" * (BODY_MAX_LENGTH + 1)})
    with size_limits.frozen(RunLimits(content_max_chars=RAISED)):
        assert mapping.validate({"text": "x" * RAISED}) == {"text": "x" * RAISED}


# ── typed values and the answer format ───────────────────────────────────────────────────────────────────────────


def test_a_typed_text_the_answer_format_and_a_list_entry_take_the_length_in_effect() -> None:
    text, items = (
        {"name": "t", "type": "text", "required": True},
        {"name": "l", "type": "list", "required": True},
    )
    schema = field_schema.json_schema([text, items])
    assert schema["properties"]["t"]["maxLength"] == BODY_MAX_LENGTH
    with pytest.raises(
        ValueError, match=rf"longer than {BODY_MAX_LENGTH} characters \(the content length"
    ):
        field_schema.coerce(text, "x" * (BODY_MAX_LENGTH + 1))
    with size_limits.frozen(RunLimits(content_max_chars=RAISED)):
        schema = field_schema.json_schema([text, items])
        assert schema["properties"]["t"]["maxLength"] == RAISED
        assert schema["properties"]["l"]["items"]["maxLength"] == RAISED
        assert field_schema.coerce(text, "x" * RAISED) == "x" * RAISED
        # the document as a whole is the answer's own budget (a file beyond it, ADR-142): only the lengths are asked here
        assert (
            field_schema.validate([text, items], {"t": "x" * RAISED, "l": ["y" * RAISED]}, None)
            == []
        )
        assert field_schema.validate([text], {"t": "x" * (RAISED + 1)}, None) == [
            f"'t' is longer than {RAISED} characters"
        ]
        assert field_schema.describe("default")["field_limits"]["extra_chars"] == RAISED


def test_a_change_of_an_artifact_node_writes_a_text_of_the_length_in_effect() -> None:
    row = {"change": "body", "value": "x" * RAISED}
    with pytest.raises(
        ValueError, match=rf"at most {BODY_MAX_LENGTH} characters \(the content length"
    ):
        artifact_changes.normalise([row])
    with size_limits.frozen(RunLimits(content_max_chars=RAISED)):
        assert artifact_changes.normalise([row])[0]["value"] == "x" * RAISED


# ── what follows from the length ─────────────────────────────────────────────────────────────────────────────────


def test_the_budgets_that_follow_from_the_length_hold_texts_of_the_raised_length() -> None:
    raised = RunLimits(content_max_chars=RAISED)
    assert raised.card_bytes == 20 * RAISED and raised.values_bytes == 10 * RAISED
    assert raised.external_prompt_chars == 2 * RAISED
    widest = "\U0001d56c" * RAISED  # four bytes in UTF-8
    card = {"id": "1", "number": 1, "title": "T" * 255, "body": widest, "notes": widest}
    with pytest.raises(ContextError, match="a run holds 2048 KiB"):
        check_card({**card, "more": widest, "most": widest})
    with size_limits.frozen(raised):
        check_card({**card, "more": widest, "most": widest})


def test_the_fixed_bounds_near_the_length_hold_a_text_of_the_most_length_a_user_may_set() -> None:
    """What stays fixed and must still hold one content text whole at the most of the setting: the first row of a query (a card body read
    from SQLite or Postgres, in UTF-8 bytes) and a carried result (rule R6)."""
    from openartifact.engine import postgres_runner, resume, sqlite_runner

    most = size_limits.CONTENT_MAX_CHARS_MAX
    assert (
        4 * most + 64 <= sqlite_runner.FIRST_ROW_LIMIT_CHARS
    )  # it counts UTF-8 bytes of the row's JSON
    assert 4 * most + 64 <= postgres_runner.FIRST_ROW_LIMIT_BYTES
    assert 2 * most <= resume.ENTRY_MAX_CHARS


def test_an_external_agent_takes_a_prompt_and_an_answer_of_the_length_in_effect() -> None:
    prompt = "p" * (2 * RAISED)
    with pytest.raises(Exception, match="longer than 200000 characters"):
        ClaudeCodeAdapter().build(AgentTask(prompt), model_key="sk-ant-api03-SECRETSECRETSECRET")
    with size_limits.frozen(RunLimits(content_max_chars=RAISED)):
        spec = ClaudeCodeAdapter().build(
            AgentTask(prompt), model_key="sk-ant-api03-SECRETSECRETSECRET"
        )
    order = json.loads(spec.context_json)
    assert order["cli"]["stdin"] == prompt
    assert order["echo_last"]["limit_bytes"] == 12 * RAISED + 64 * 1024


def test_the_job_script_keeps_an_answer_of_the_most_length_whole_within_the_limit_of_the_order() -> (
    None
):
    from openartifact.agents.external import job_script

    most = RunLimits(content_max_chars=size_limits.CONTENT_MAX_CHARS_MAX).external_answer_bytes
    assert most <= job_script.LAST_MOST_BYTES
    answer = "\U0001f600" * size_limits.CONTENT_MAX_CHARS_MAX
    line = json.dumps({"type": "result", "result": answer})
    assert json.loads(job_script.shorten(line, [], most))["result"] == answer
    assert "result_truncated" in json.loads(
        job_script.shorten(line, [])
    )  # the default limit is the standard's


# ── a run keeps the length it froze ──────────────────────────────────────────────────────────────────────────────
# The run starts while a text may have 150,000 characters; the length is lowered to the standard while the run waits; each reader is then
# asked about a text of 150,000 characters. Outside the run, at the standard, the same reader says no.

LONG = "x" * RAISED


def _no(call: Callable[[], Any]) -> bool:
    try:
        call()
    except (ValueError, ValidationError, SettingError, ContextError):
        return False
    return True


async def _a_typed_text() -> bool:
    return _no(lambda: field_schema.coerce({"name": "t", "type": "text"}, LONG))


async def _a_node_setting() -> bool:
    code = next(s for s in node_type(NodeKind.CODE).settings if s.key == "code")
    return _no(lambda: code.validate(LONG))


async def _a_change_of_the_card() -> bool:
    return _no(lambda: artifact_changes.normalise([{"change": "body", "value": LONG}]))


async def _a_comment_of_the_artifact_node() -> bool:
    view = RunView(RunContext.initial({"id": "1", "number": 1, "title": "T"}), NodeIndex())
    return _no(lambda: checked_text(view, LONG, "comment"))


async def _a_comment_written_by_the_run() -> bool:
    return _no(lambda: CommentWrite(body=LONG))


async def _the_answer_format() -> bool:
    schema = field_schema.json_schema([{"name": "t", "type": "text", "required": True}])
    return bool(schema["properties"]["t"]["maxLength"] == RAISED)


async def _a_github_text() -> bool:
    shaped = github_runner._of_one(github_runner._shape_issue)({"body": LONG})
    return bool(shaped["body"] == LONG)


async def _the_card_of_the_run() -> bool:
    widest = "\U0001d56c" * RAISED
    return _no(
        lambda: check_card({"title": "T", "body": widest, "a": widest, "b": widest, "c": widest})
    )


READERS: dict[str, Callable[[], Coroutine[Any, Any, bool]]] = {
    "a typed text (an input, an output)": _a_typed_text,
    "a node setting": _a_node_setting,
    "a change of the card": _a_change_of_the_card,
    "a comment of the Artifact node": _a_comment_of_the_artifact_node,
    "a comment the run writes": _a_comment_written_by_the_run,
    "the answer format": _the_answer_format,
    "a text of a GitHub object": _a_github_text,
    "the card of the run": _the_card_of_the_run,
}


class _Probe:
    """Stands in for the Timer node: waits until the test lets it go, then asks a reader of the length and keeps its answer."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.ask: Callable[[], Awaitable[bool]] | None = None
        self.answer: bool | None = None

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        await asyncio.to_thread(self.go.wait, 10)
        assert self.ask is not None
        self.answer = await self.ask()
        return NodeResult("pass")


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> Generator[_Probe, None, None]:
    found = _Probe()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))
    yield found
    found.go.set()


@pytest.mark.parametrize("reader", list(READERS))
def test_a_reader_of_the_length_in_a_run_reads_the_length_the_run_froze(
    client: TestClient, probe: _Probe, reader: str
) -> None:
    ask = READERS[reader]
    assert asyncio.run(ask()) is False, "at the standard length the text is too long"
    probe.ask = ask
    _raise(client)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=slow_pipeline(client, seconds=1)["id"])
    _raise(client, BODY_MAX_LENGTH)  # after the start: not this execution's
    probe.go.set()
    wait_for_run(client, task, "done")
    assert probe.answer is True


# ── end to end: the API stores it, a run carries it to the model and writes it ────────────────────────────────────


def test_a_text_of_the_raised_length_goes_from_the_api_through_a_run_to_the_model_and_a_comment(
    api: TestClient, llm: FakeLlm
) -> None:
    _raise(api)
    body = ("Größe und Übergabe ${not.a.reference}\n" * 5000)[: RAISED - 1] + "."
    assert len(body) == RAISED
    task = post(api, "/api/tasks", title="Long", body=body)
    agent = make_agent(api, user_prompt="${input.b}", inputs=[{"name": "b", "required": True}])
    note = ("artifact", "Note", {"operation": "Add comment", "text": "${card.body}"})
    run = _run(api, _flow(api, agent, "b = ${card.body}", before=[note]), task)
    assert run["status"] == "done"
    assert _asked(llm) == body, "the agent's input and the prompt the model received are whole"
    comments = api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["body"] for c in comments] == [body], "the run wrote it whole"


# ── a length lowered later: what is stored stays readable, runs, and can be edited as it is ─────────────────────────


def test_content_stored_at_a_larger_length_stays_readable_and_editable_as_it_is_after_the_length_is_lowered(
    client: TestClient,
) -> None:
    _raise(client)
    long = "y" * RAISED
    fields = [
        {"name": "notes", "label": "Notes", "kind": "text"},
        {"name": "tag", "label": "Tag", "kind": "text"},
    ]
    assert client.put("/api/artifact-fields", json={"fields": fields}).status_code == 200
    capped = [*fields, {"name": "short", "label": "Short", "kind": "text", "max_length": RAISED}]
    assert client.put("/api/artifact-fields", json={"fields": capped}).status_code == 200
    task = post(client, "/api/tasks", title="Long", body=long, fields={"notes": long})
    comment = post(client, f"/api/tasks/{task['id']}/comments", body=long)
    agent = post(client, "/api/agents", name="Long", draft={"system_prompt": long})

    _raise(client, BODY_MAX_LENGTH)  # nothing is cut, nothing is refused that is not written again

    read = client.get(f"/api/tasks/{task['id']}").json()
    assert read["body"] == long and read["fields"]["notes"] == long
    assert client.get(f"/api/tasks/{task['id']}/comments").json()[0]["body"] == long
    assert client.get(f"/api/agents/{agent['id']}").json()["draft"]["system_prompt"] == long
    # a change of something else is taken: the title, another field, the field definitions sent again as they are
    assert client.patch(f"/api/tasks/{task['id']}", json={"title": "Renamed"}).status_code == 200
    other = client.patch(f"/api/tasks/{task['id']}", json={"fields": {"tag": "t"}})
    assert other.status_code == 200, other.text
    assert other.json()["fields"] == {"notes": long, "tag": "t"}
    assert client.put("/api/artifact-fields", json={"fields": capped}).status_code == 200
    # a write of the long text is held to the length in effect and says which setting
    refused = client.patch(f"/api/tasks/{task['id']}", json={"body": long + "!"})
    assert refused.status_code == 422
    assert f"at most {BODY_MAX_LENGTH} characters {NAMED}" in refused.text
    refused = client.patch(f"/api/tasks/{task['id']}/comments/{comment['id']}", json={"body": long})
    assert refused.status_code == 422 and NAMED in refused.text
    assert client.get(f"/api/tasks/{task['id']}").json()["body"] == long, (
        "the refused write changed nothing"
    )


def test_an_agent_whose_prompt_is_longer_than_a_lowered_length_still_runs_with_its_whole_prompt(
    api: TestClient, llm: FakeLlm
) -> None:
    _raise(api)
    prompt = "z" * (RAISED - 20) + " ${input.b}"
    agent = make_agent(api, user_prompt=prompt, inputs=[{"name": "b", "required": True}])
    _raise(api, BODY_MAX_LENGTH)
    task = post(api, "/api/tasks", title="Short", body="short")
    _run(api, _flow(api, agent, "b = ${card.body}"), task)
    assert _asked(llm) == "z" * (RAISED - 20) + " short", (
        "the stored prompt is frozen and sent whole"
    )
