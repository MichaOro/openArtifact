"""The sizes a user sets (ADR-178; card #643, the first work package of card #632): the length of a content text, the size of a value a run
keeps whole and the default size of a Build Context package. They are stored, served and frozen like the run limits, checked against each
other and the instance (one sentence on a refusal, notes otherwise), the code runner takes the largest of them, and the one place that reads
them (``engine/limits.current``) gives each entry path its values: a request and the MCP server the stored ones, the background of the
application the stored ones, a node of a run (also of a called pipeline, a queued start and a guard's action) the ones its execution froze;
nothing entered, today's. Nothing reads them yet besides these checks: with the defaults everything is as it was."""

from __future__ import annotations

import asyncio
import itertools
import json
import shutil
import sqlite3
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import AfterValidator, BaseModel, ValidationError

from openartifact.agents import tool_slot
from openartifact.agents.external import claude_code, job_script
from openartifact.agents.tool_slot import SLOT as TOOLS_SLOT
from openartifact.agents.tool_slot import ToolEnv, ToolFunction, ToolSpec
from openartifact.app import _create_app
from openartifact.artifact_fields import rules as field_rules
from openartifact.config import Settings
from openartifact.engine import code_runner, context, context_builder, resume
from openartifact.engine import limits as size_limits
from openartifact.engine import runner as engine_runner
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.limits import RunLimits
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import _GuardHooks, _Walk
from openartifact.graph.node_types import Ports
from openartifact.models import NodeKind
from openartifact.runtime import protocol
from openartifact.runtime import runner as runtime_runner
from openartifact.schemas_common import BODY_MAX_LENGTH
from openartifact_core import BackgroundTask, Distribution, DistributionContext
from openartifact_core.lifecycle import TASKS_SLOT
from tests.helpers import (
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
    wait_until,
)

URL = "/api/settings/run-limits"
MIB = 1024 * 1024
#: What rule R11 says when the user's Data storage limit is below a whole value (card #632 WP5: at the defaults the stored output follows the size
#: of a value, and no note stands; until WP5 this was the note of the defaults, with 262144 characters).
R11_TAIL = (
    "(Settings > Personal > Data storage). After the run, after a restart and after a question or a handover, a node whose reference reads such "
    "a value fails and says why"
)


def _refused(answer: Any) -> str:
    assert answer.status_code == 422, answer.text
    detail = answer.json()["detail"]
    assert isinstance(detail, str), detail  # one sentence, not a list of field errors
    return detail


# ── stored, served and frozen like the run limits ───────────────────────────────────────────────────────────────────


def test_the_sizes_have_todays_values_their_bounds_and_the_facts_of_the_instance(
    client: TestClient,
) -> None:
    read = client.get(URL).json()
    assert (read["content_max_chars"], read["value_max_kib"], read["context_default_kib"]) == (
        100_000,
        960,
        960,
    )
    assert read["content_max_chars_bounds"] == [100_000, 250_000]
    assert read["value_max_kib_bounds"] == [960, 2048]
    assert read["context_default_kib_bounds"] == [1, 960]  # up to the size of a whole value
    assert (read["max_request_bytes"], read["run_inputs_max_bytes"]) == (8 * MIB, 8 * MIB)
    assert (
        read["notes"] == []
    )  # the stored output follows the size of a value: R11 holds at the defaults (card #632 WP5)
    assert read["updated_at"] is None


def test_a_size_is_changed_by_itself_and_the_others_keep_their_values(
    client: TestClient, published: list[tuple[str, dict[str, Any]]]
) -> None:
    changed = client.put(URL, json={"value_max_kib": 1024}).json()
    assert (changed["value_max_kib"], changed["context_default_kib_bounds"]) == (1024, [1, 1024])
    changed = client.put(URL, json={"context_default_kib": 1024}).json()
    assert (changed["context_default_kib"], changed["value_max_kib"]) == (1024, 1024)
    changed = client.put(URL, json={"content_max_chars": 150_000}).json()
    assert (changed["content_max_chars"], changed["value_max_kib"], changed["max_steps"]) == (
        150_000,
        1024,
        1000,
    )
    assert client.put(URL, json={"max_steps": 50}).json()["content_max_chars"] == 150_000
    assert ("settings.changed", {"run_limits": client.get(URL).json()}) in published
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        rows = dict(db.execute("SELECT key, value FROM app_settings WHERE key LIKE 'run.%'"))
    assert {k: json.loads(v) for k, v in rows.items() if k != "run.max_steps"} == {
        "run.content_max_chars": 150_000,
        "run.value_max_kib": 1024,
        "run.context_default_kib": 1024,
    }


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("content_max_chars", 99_999, "Input should be greater than or equal to 100000"),
        ("content_max_chars", 250_001, "Input should be less than or equal to 250000"),
        ("value_max_kib", 959, "Input should be greater than or equal to 960"),
        ("value_max_kib", 2049, "Input should be less than or equal to 2048"),
        ("context_default_kib", 0, "Input should be greater than or equal to 1"),
        (
            "content_max_chars",
            "many",
            "Input should be a valid integer, unable to parse string as an integer",
        ),
    ],
)
def test_a_size_outside_its_bounds_is_refused_with_its_bound(
    client: TestClient, field: str, value: Any, message: str
) -> None:
    answer = client.put(URL, json={field: value})
    assert answer.status_code == 422
    (error,) = answer.json()["detail"]
    assert (error["loc"], error["msg"]) == (["body", field], message)
    assert (
        client.get(URL).json()[field]
        == {
            "content_max_chars": 100_000,
            "value_max_kib": 960,
            "context_default_kib": 960,
        }[field]
    )  # nothing stored


def test_an_older_snapshot_gets_todays_sizes() -> None:
    older = {"limits": {"max_steps": 20, "time_limit_minutes": 3, "workbench_max_total_kib": 7}}
    frozen = RunLimits.of_snapshot(older)
    assert (frozen.content_max_chars, frozen.value_max_kib, frozen.context_default_kib) == (
        100_000,
        960,
        960,
    )
    assert (frozen.max_steps, frozen.workbench_max_total_kib) == (20, 7)
    newer = RunLimits.of_snapshot({"limits": {"content_max_chars": 150_000, "value_max_kib": 1024}})
    assert (newer.content_max_chars, newer.value_max_kib, newer.context_default_kib) == (
        150_000,
        1024,
        960,
    )


def test_at_the_defaults_every_derived_value_is_todays_constant() -> None:
    """Section 3 of the inventory: what follows from the sizes. At the defaults each is the constant the code has today, so the packages that
    switch the code to them (WP2, WP3a) change nothing for a user who keeps the defaults."""
    today = RunLimits()
    assert today.content_max_chars == BODY_MAX_LENGTH
    assert today.whole_value_bytes == context.WHOLE_VALUE_LIMIT_BYTES
    assert (
        today.whole_value_bytes == context_builder.LIMIT_MAX == context_builder.ITEM_MAX
    )  # the most of a package and of an item
    assert today.context_default_bytes == context_builder.LIMIT_DEFAULT
    assert today.full_output_chars == context.FULL_OUTPUT_LIMIT_CHARS
    assert today.full_output_chars == code_runner.MAX_DATA_JSON_CHARS
    assert today.restore_bytes == context.CONTEXT_FILE_RESTORE_LIMIT_BYTES
    assert today.card_bytes == context.CARD_LIMIT_BYTES == context.RENDER_LIMIT_BYTES
    assert today.values_bytes == field_rules.VALUES_LIMIT_BYTES
    assert today.external_answer_bytes == job_script.LAST_LIMIT_BYTES
    assert today.external_prompt_chars == claude_code.MAX_PROMPT_CHARS


# ── the rules: one sentence that names what the value needs ─────────────────────────────────────────────────────────


def test_a_build_context_default_larger_than_a_whole_value_is_refused(client: TestClient) -> None:
    sentence = _refused(client.put(URL, json={"context_default_kib": 1000}))
    assert sentence == (
        "context_default_kib 1000 needs value_max_kib ≥ 1000 (it is 960): a Build Context package is never larger than a whole value"
    )
    assert (
        client.put(URL, json={"value_max_kib": 1024, "context_default_kib": 1000}).status_code
        == 200
    )
    # lowering the whole value under the stored default is the same rule
    sentence = _refused(client.put(URL, json={"value_max_kib": 960}))
    assert sentence.startswith("context_default_kib 1000 needs value_max_kib ≥ 1000 (it is 960)")
    read = client.get(URL).json()
    assert (read["value_max_kib"], read["context_default_kib"]) == (1024, 1000)  # nothing stored


def test_a_content_length_that_does_not_fit_a_whole_value_is_refused(client: TestClient) -> None:
    sentence = _refused(client.put(URL, json={"content_max_chars": 250_000}))
    assert sentence == (
        "content_max_chars 250000 needs value_max_kib ≥ 1041 (it is 960): one text of that length in the widest characters must fit in a "
        "whole value"
    )
    assert client.get(URL).json()["content_max_chars"] == 100_000
    assert (
        client.put(URL, json={"content_max_chars": 229_376}).status_code == 200
    )  # the most 960 KiB hold
    assert (
        client.put(URL, json={"content_max_chars": 250_000, "value_max_kib": 1041}).status_code
        == 200
    )


def _app(settings: Settings, **changes: Any) -> TestClient:
    return TestClient(_create_app(settings.model_copy(update=changes)))


def test_a_content_length_a_request_cannot_carry_is_refused_naming_the_variable(
    migrated_settings: Settings,
) -> None:
    with _app(migrated_settings, max_request_bytes=MIB) as client:
        body = {"content_max_chars": 250_000, "value_max_kib": 1041}
        sentence = _refused(client.put(URL, json=body))
        assert sentence == (
            "content_max_chars 250000 needs OPENARTIFACT_MAX_REQUEST_BYTES ≥ 1065536 (it is 1048576): one text of that length in the widest "
            "characters must fit in a request"
        )
        assert client.get(URL).json()["max_request_bytes"] == MIB


def test_a_content_length_the_inputs_of_a_call_cannot_carry_is_refused_naming_the_variable(
    migrated_settings: Settings,
) -> None:
    with _app(migrated_settings, run_inputs_max_bytes=450_000) as client:
        sentence = _refused(client.put(URL, json={"content_max_chars": 120_000}))
        assert sentence == (
            "content_max_chars 120000 needs OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ 480000 (it is 450000): one text input of that length in the "
            "widest characters must fit in the inputs of a call"
        )
        assert client.put(URL, json={"content_max_chars": 112_500}).status_code == 200


def test_sizes_whose_request_to_the_code_runner_does_not_fit_are_refused(
    migrated_settings: Settings,
) -> None:
    with _app(migrated_settings, run_inputs_max_bytes=20 * MIB) as client:
        body = {"content_max_chars": 250_000, "value_max_kib": 2048}
        sentence = _refused(client.put(URL, json=body))
        assert sentence == (
            "value_max_kib 2048 with content_max_chars 250000 needs OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≤ 18838144 (it is 20971520): "
            "a request to the code runner takes at most 33554432 bytes"
        )
        assert client.get(URL).json()["value_max_kib"] == 960
        # the defaults fit with these inputs: no note about the runner
        assert not [n for n in client.get(URL).json()["notes"] if "code runner" in n]


def test_a_rule_the_environment_breaks_at_the_defaults_refuses_no_change_and_is_a_note(
    migrated_settings: Settings,
) -> None:
    """The operator's inputs of 64 KiB do not hold one text of today's length: that is the operator's to change, so it refuses no change
    of the user (not of another limit, not of a size) and the read says it."""
    with _app(migrated_settings, run_inputs_max_bytes=64 * 1024) as client:
        assert client.put(URL, json={"max_steps": 50}).status_code == 200
        answer = client.put(URL, json={"content_max_chars": 120_000})
        assert answer.status_code == 200, answer.text
        assert answer.json()["notes"][:2] == [
            "content_max_chars 120000 needs OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ 480000 (it is 65536): one text input of that length in the "
            "widest characters must fit in the inputs of a call",
            "Twenty text inputs of 120000 characters in the widest characters need OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ 9600000 (it is 65536); "
            "a call whose inputs are larger fails",
        ]


def test_the_notes_name_the_margins_and_the_stored_output(client: TestClient) -> None:
    assert (
        client.put("/api/settings/personal", json={"storage_step_output_kib": 128}).status_code
        == 200
    )
    notes = client.put(URL, json={"content_max_chars": 210_000}).json()["notes"]
    assert notes == [
        "Ten texts of 210000 characters in the widest characters need OPENARTIFACT_MAX_REQUEST_BYTES ≥ 8465536 (it is 8388608); a request "
        "that carries them is refused with 413",
        "Twenty text inputs of 210000 characters in the widest characters need OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ 16800000 (it is 8388608); "
        "a call whose inputs are larger fails",
        "A step output of 210000 characters is stored cut after the run: the longest stored output of a step is 131072 characters "
        "(Settings > Personal > Data storage)",
        "A whole value of 960 KiB is kept whole while the run lasts but stored cut after it: the longest stored output of a step is 131072 "
        f"characters {R11_TAIL}",
    ]
    assert client.get(URL).json()["notes"] == notes


def test_r11_follows_the_user_s_data_storage_limit_and_the_size_of_a_value(
    client: TestClient,
) -> None:
    """Card #632 WP5: no note at the defaults nor at a larger size of a value; a note only while the user's own limit of a stored output (of a step
    or of the whole execution) is below a whole value, and it says the larger size."""
    assert client.put(URL, json={"value_max_kib": 2048}).json()["notes"] == []
    personal = "/api/settings/personal"
    assert client.put(personal, json={"storage_run_output_kib": 1500}).status_code == 200
    assert client.get(URL).json()["notes"] == [
        "A whole value of 2048 KiB is kept whole while the run lasts but stored cut after it: the longest stored output of a step is 1536000 "
        f"characters {R11_TAIL}"
    ]
    assert client.put(personal, json={"storage_run_output_kib": None}).status_code == 200
    assert client.get(URL).json()["notes"] == []


# ── the code runner takes the largest sizes (R6, R9, R10; the application and the runner come from one image) ────────


def test_the_runner_takes_the_largest_sizes_a_user_can_set() -> None:
    largest = RunLimits(
        content_max_chars=size_limits.CONTENT_MAX_CHARS_MAX,
        value_max_kib=size_limits.VALUE_MAX_KIB_MAX,
    )
    inputs = Settings().run_inputs_max_bytes
    assert size_limits.runner_request_bytes(largest, inputs) == 23_104_896  # 23.1 MB
    assert (
        size_limits.runner_request_bytes(largest, inputs) <= protocol.MAX_REQUEST_BYTES == 32 * MIB
    )
    # R10: the tail holds the longest result line (a whole output, vars of 32 KiB, a margin) and an external agent's answer with the git line
    assert protocol.TAIL_BYTES == 4 * MIB
    assert largest.full_output_chars + 32 * 1024 + 64 * 1024 <= protocol.TAIL_BYTES
    assert 12 * largest.content_max_chars + job_script.GIT_LIMIT_BYTES <= protocol.TAIL_BYTES
    assert largest.external_answer_bytes + job_script.GIT_LIMIT_BYTES <= protocol.TAIL_BYTES
    # code of the longest content; two outputs at their highest limit with their tails fit the answer line
    assert protocol.MAX_CODE_CHARS == size_limits.CONTENT_MAX_CHARS_MAX
    output_max = protocol.JobLimits.model_fields["output_bytes"].metadata[-1].le
    assert 2 * (output_max + protocol.TAIL_BYTES) <= protocol.MAX_OUTCOME_BYTES
    # R6 and R7: the longest content is stored whole as a step output and carried twice in a block
    assert resume.ENTRY_MAX_CHARS >= 2 * size_limits.CONTENT_MAX_CHARS_MAX
    assert engine_runner.RESULT_OUTPUT_LIMIT_CHARS >= size_limits.CONTENT_MAX_CHARS_MAX


def test_the_application_and_the_runner_keep_the_same_tail_and_request_limit() -> None:
    assert (
        code_runner.TAIL_BYTES == protocol.TAIL_BYTES
    )  # the in-process runtime of the application
    assert vars(runtime_runner)["TAIL_BYTES"] == protocol.TAIL_BYTES  # the runner service
    assert vars(runtime_runner)["MAX_REQUEST_BYTES"] == protocol.MAX_REQUEST_BYTES


def _job(code: str) -> protocol.JobRequest:
    limits = protocol.JobLimits(
        timeout_seconds=10,
        memory_mb=64,
        processes=4,
        cpus=1.0,
        file_mb=1,
        open_files=64,
        output_bytes=1024,
    )
    return protocol.JobRequest(job_id="0" * 32, language="python", code=code, limits=limits)


def test_a_job_with_code_of_the_longest_content_is_a_request_the_runner_reads() -> None:
    longest = "#" * size_limits.CONTENT_MAX_CHARS_MAX
    job = _job(longest)
    assert protocol.JobRequest.model_validate_json(job.model_dump_json()).code == longest
    with pytest.raises(ValidationError, match="at most 250000 characters"):
        _job(longest + "#")


# ── where the sizes in effect come from: each entry path ────────────────────────────────────────────────────────────


def test_with_nothing_entered_the_sizes_are_todays_and_a_frozen_block_is_undone() -> None:
    assert size_limits.current() == RunLimits()
    assert (
        size_limits.content_chars(),
        size_limits.whole_value_bytes(),
        size_limits.context_default_bytes(),
    ) == (100_000, 983_040, 983_040)
    with size_limits.frozen(RunLimits(content_max_chars=150_000)):
        assert size_limits.content_chars() == 150_000
        with size_limits.frozen(RunLimits(value_max_kib=1024)):
            assert size_limits.whole_value_bytes() == 1024 * 1024
        assert size_limits.content_chars() == 150_000
    assert size_limits.current() == RunLimits()


class _Probe(BaseModel):
    """A request body whose validator reads the content length, as the content strings will (WP3a)."""

    text: Annotated[str, AfterValidator(lambda v: f"{v}:{size_limits.content_chars()}")]


def _probe_routes(app: FastAPI) -> None:
    async def asynchronous() -> dict[str, int]:
        return size_limits.current().to_data()

    def synchronous() -> dict[str, int]:  # runs in the thread pool
        return size_limits.current().to_data()

    async def validated(body: _Probe) -> dict[str, str]:
        return {"text": body.text}

    app.add_api_route("/api/test-size-limits/async", asynchronous)
    app.add_api_route("/api/test-size-limits/sync", synchronous)
    app.add_api_route("/api/test-size-limits/body", validated, methods=["POST"])


def test_a_request_reads_the_sizes_stored_now_and_nothing_outside_it_does(
    client: TestClient,
) -> None:
    _probe_routes(client.app)  # type: ignore[arg-type]
    assert client.get("/api/test-size-limits/async").json()["content_max_chars"] == 100_000
    client.put(URL, json={"content_max_chars": 150_000, "value_max_kib": 1024})
    for path in ("async", "sync"):
        seen = client.get(f"/api/test-size-limits/{path}").json()
        assert (seen["content_max_chars"], seen["value_max_kib"]) == (150_000, 1024), path
    assert client.post("/api/test-size-limits/body", json={"text": "t"}).json() == {
        "text": "t:150000"
    }  # the body is validated with the stored value
    assert (
        size_limits.current() == RunLimits()
    )  # the test itself is no request: nothing leaked into it


def test_two_applications_one_after_the_other_read_their_own_sizes(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    """No variable of a module carries the sizes: a second application in the same process reads its own database, not what the first had."""
    second = tmp_path / "second"
    second.mkdir()
    name = migrated_settings.database_filename
    shutil.copy(migrated_settings.data_dir / name, second / name)
    with TestClient(_create_app(migrated_settings)) as first:
        _probe_routes(first.app)  # type: ignore[arg-type]
        first.put(URL, json={"content_max_chars": 150_000})
        assert first.get("/api/test-size-limits/async").json()["content_max_chars"] == 150_000
    assert size_limits.current() == RunLimits()
    with TestClient(
        _create_app(migrated_settings.model_copy(update={"data_dir": second}))
    ) as other:
        _probe_routes(other.app)  # type: ignore[arg-type]
        assert other.get("/api/test-size-limits/async").json()["content_max_chars"] == 100_000


TOKEN = "size-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


def _sizes_tool(env: ToolEnv) -> ToolFunction:
    async def size_probe() -> dict[str, Any]:
        """The sizes in effect where the tool runs."""
        return {"content_max_chars": size_limits.content_chars(), "surface": env.surface}

    return size_probe


@pytest.fixture
def probed(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[TestClient, dict[str, int]], None, None]:
    """The application with a distribution that adds an MCP tool and a background task, both reporting the sizes in effect where they run."""
    from openartifact.distribution import DISTRIBUTION

    background: dict[str, int] = {}

    async def watch() -> None:
        while True:
            background["content_max_chars"] = size_limits.content_chars()
            await asyncio.sleep(0.02)

    def register(ctx: DistributionContext) -> None:
        spec = ToolSpec("size_probe", "read", ("mcp",), "The sizes in effect.", _sizes_tool)
        ctx.contribute(TOOLS_SLOT, spec.name, spec, order=10_100)
        ctx.contribute(
            TASKS_SLOT, "size_probe", BackgroundTask("size_probe", lambda app: watch()), order=900
        )

    extra = Distribution("sizes", "0.1", register, needs=("openartifact",))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [DISTRIBUTION, extra])
    monkeypatch.chdir(migrated_settings.data_dir)
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    try:
        with TestClient(_create_app(settings), headers=HEADERS) as client:
            yield client, background
    finally:
        tool_slot.activate(tool_slot.ToolSet())  # no extra tool outlives the test


def _mcp_sizes(client: TestClient) -> int:
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "size_probe", "arguments": {}},
        },
    )
    assert response.status_code == 200, response.text
    answer = response.json()["result"]["structuredContent"]
    assert answer["surface"] == "mcp"
    return int(answer["content_max_chars"])


def test_the_mcp_server_reads_the_sizes_stored_now(
    probed: tuple[TestClient, dict[str, int]],
) -> None:
    client, _ = probed
    assert _mcp_sizes(client) == 100_000
    assert client.put(URL, json={"content_max_chars": 150_000}).status_code == 200
    assert _mcp_sizes(client) == 150_000


def test_the_background_of_the_application_reads_the_sizes_stored_now(
    probed: tuple[TestClient, dict[str, int]],
) -> None:
    client, background = probed
    wait_until(lambda: background.get("content_max_chars"), lambda v: v == 100_000)
    assert client.put(URL, json={"content_max_chars": 150_000}).status_code == 200
    wait_until(lambda: background.get("content_max_chars"), lambda v: v == 150_000)


class _NodeProbe:
    """Stands in for the Timer node: waits until the test lets it go, then notes the content length in effect, per card."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.seen: dict[str, int] = {}

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        await asyncio.to_thread(self.go.wait, 10)
        self.seen[view.task_id] = size_limits.content_chars()
        return NodeResult("pass")


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> Generator[_NodeProbe, None, None]:
    found = _NodeProbe()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))
    yield found
    found.go.set()


def test_a_node_of_a_run_reads_the_sizes_its_execution_froze(
    client: TestClient, probe: _NodeProbe
) -> None:
    client.put(URL, json={"content_max_chars": 150_000})
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=slow_pipeline(client, seconds=1)["id"])
    client.put(URL, json={"content_max_chars": 200_000})  # after the start: not this execution's
    probe.go.set()
    wait_for_run(client, task, "done")
    assert probe.seen == {task["id"]: 150_000}


def test_a_called_pipeline_reads_the_sizes_of_its_execution(
    client: TestClient, probe: _NodeProbe
) -> None:
    client.put(URL, json={"content_max_chars": 150_000})
    inner = slow_pipeline(client, seconds=1)
    outer = post(client, "/api/pipelines", name="Outer")
    for edge in client.get(graph_url(outer)).json()["edges"]:
        client.delete(f"{graph_url(outer)}/edges/{edge['id']}")
    call = node(client, outer, "pipeline")
    link(client, outer, call, inner)
    connect(client, outer, kind_of(client, outer, "trigger"), "out", call, "in")
    connect(client, outer, call, "out", kind_of(client, outer, "complete"), "in")
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=outer["id"])
    client.put(URL, json={"content_max_chars": 200_000})
    probe.go.set()
    wait_for_run(client, task, "done")
    assert probe.seen == {task["id"]: 150_000}


def test_a_queued_start_begun_by_the_end_of_another_run_reads_its_own_sizes(
    client: TestClient, probe: _NodeProbe
) -> None:
    """The queued start begins in the task of the run that ended (it inherits that run's frozen sizes); its own execution enters its own."""
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200
    )
    pipeline = slow_pipeline(client, seconds=1)
    client.put(URL, json={"content_max_chars": 150_000})
    first, second = make_task(client, "First"), make_task(client, "Second")
    post(client, f"/api/tasks/{first['id']}/run", pipeline_id=pipeline["id"])
    client.put(URL, json={"content_max_chars": 200_000})
    queued = client.post(f"/api/tasks/{second['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert (queued.status_code, queued.json()["status"]) == (202, "queued")
    probe.go.set()
    wait_for_run(client, second, "done")
    assert probe.seen == {first["id"]: 150_000, second["id"]: 200_000}


def _edge(source: str, port: str, target: str, target_port: str) -> dict[str, str]:
    return {
        "id": f"{source}-{port}-{target}",
        "source_id": source,
        "source_port": port,
        "target_id": target,
        "target_port": target_port,
    }


def test_a_guard_action_reads_the_sizes_of_its_run_wherever_the_guard_decides(
    client: TestClient, probe: _NodeProbe
) -> None:
    nodes: list[dict[str, Any]] = [
        {"id": "trigger", "kind": NodeKind.TRIGGER, "name": "Start", "config": {}},
        {"id": "probe", "kind": NodeKind.TIMER, "name": "Probe", "config": {}},
        {"id": "output", "kind": NodeKind.OUTPUT, "name": "End", "config": {}},
    ]
    edges = []
    for before, after in itertools.pairwise(
        nodes
    ):  # as tests/test_guard_poll.py wires a guard action
        edges.append(_edge(before["id"], Ports.OUT, after["id"], Ports.IN))
        edges.append(_edge(before["id"], Ports.PASS, after["id"], Ports.PASS))
        edges.append(_edge(before["id"], Ports.FAIL, after["id"], Ports.NEXT))
    definition = {"name": "Body", "nodes": nodes, "edges": edges}
    walk = _Walk("card", None, {"id": "pipe", "guard_definitions": {"body": definition}})
    walk.limits = RunLimits(content_max_chars=180_000)
    guard = {"id": "g1", "name": "Watcher", "definition_id": "body"}
    engine = client.app.state.engine  # type: ignore[attr-defined]
    probe.go.set()

    async def decide_elsewhere() -> tuple[int, int]:
        # the guard decides in a task that has other sizes in effect (a request's): its action still has the run's
        with size_limits.frozen(RunLimits(content_max_chars=111_111)):
            await _GuardHooks(engine, walk).run_body(guard, {})
            return probe.seen["card"], size_limits.content_chars()

    assert client.portal is not None
    assert client.portal.call(decide_elsewhere) == (
        180_000,
        111_111,
    )  # and the block is undone after it
