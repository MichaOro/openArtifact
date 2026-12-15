"""``${now}``, the time a node is evaluated at (card #448, ADR-082 addendum on the context references).

UTC, ISO 8601 to the second with ``Z``; read when the node is evaluated, never frozen per run; allowed in every setting that reads references and
not in the source of a Code node. The clock is replaced in every test (``engine/clock.py``): nothing here depends on the real time.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.render import resolve_inputs
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import clock
from openartifact.engine.branching import evaluate_if
from openartifact.engine.context import (
    CANDIDATE,
    ContextError,
    NodeIndex,
    Reference,
    RunContext,
    RunView,
    check_url_placement,
    parse,
    problems,
    references_in,
    resolve,
)
from openartifact.engine.executors import EXECUTORS, Limits
from openartifact.engine.fields import run_set
from openartifact.engine.http_runner import run_http
from openartifact.graph.node_types import node_type
from openartifact.models import NodeKind
from tests.helpers import if_config
from tests.test_http_runner import _Handler, server
from tests.test_preflight import _action, _findings
from tests.test_script_node import _node as _code_node
from tests.test_script_node import _outcome, _Runtime

__all__ = ["server"]  # the fixture of the HTTP node tests, used by name

START = datetime(2026, 12, 3, 9, 15, 0, 400000, tzinfo=UTC)


class Ticking:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.at = START

    def __call__(self) -> datetime:
        return self.at

    def advance(self, **how_much: float) -> None:
        self.at += timedelta(**how_much)


@pytest.fixture
def ticking(monkeypatch: pytest.MonkeyPatch) -> Ticking:
    clock_of_the_test = Ticking()
    monkeypatch.setattr(clock, "utcnow", clock_of_the_test)
    return clock_of_the_test


def _view() -> RunView:
    return RunView(RunContext(), NodeIndex.of_graphs([{"name": "A", "nodes": []}]))


# ── the reference ────────────────────────────────────────────────────


def test_now_is_a_reference_of_its_own_kind() -> None:
    assert parse("now") == Reference("now", "now")
    assert [shown for shown, _, _ in references_in("at ${now} and ${now}")] == ["${now}", "${now}"]
    assert (
        CANDIDATE.search("x ${nowhere} y") is None
    )  # a name that only starts with it is no reference
    assert CANDIDATE.search("${HOME}") is None


def test_now_takes_no_path() -> None:
    with pytest.raises(ContextError, match=r"malformed reference \$\{now\.year\}"):
        parse("now.year")
    ((shown, ref, problem),) = references_in("${now.year}")
    assert (shown, ref) == ("${now.year}", None) and "malformed reference" in problem


def test_the_text_is_utc_iso_8601_to_the_second_with_z(ticking: Ticking) -> None:
    assert _view().render("${now}") == "2026-12-03T09:15:00Z"
    assert _view().render("at ${now}!") == "at 2026-12-03T09:15:00Z!"


def test_it_is_read_when_the_text_is_evaluated_and_not_frozen_by_the_run(ticking: Ticking) -> None:
    context = RunContext()
    view = RunView(context, NodeIndex.of_graphs([{"name": "A", "nodes": []}]))
    first = view.render("${now}")
    ticking.advance(minutes=7, seconds=3)
    assert first == "2026-12-03T09:15:00Z"
    assert view.render("${now}") == "2026-12-03T09:22:03Z"
    assert resolve(parse("now"), context, view.index) == "2026-12-03T09:22:03Z"
    assert "09:" not in context.dumps()  # the context of the run holds no time of this


def test_a_clock_of_another_zone_is_shown_in_utc(ticking: Ticking) -> None:
    ticking.at = datetime(2026, 12, 3, 0, 30, 0, tzinfo=timezone(timedelta(hours=2)))
    assert _view().render("${now}") == "2026-12-02T22:30:00Z"


def test_the_check_when_saving_has_no_hint_for_now_and_one_for_the_malformed() -> None:
    local = NodeIndex.of_graphs([{"name": "A", "nodes": []}])
    assert problems("${now}", local, lambda key: False) == []
    hints = problems("${now.x}", local, lambda key: False)
    assert len(hints) == 1 and "malformed reference ${now.x}" in hints[0]


def test_the_check_knows_the_time_formats_and_names_an_unknown_code() -> None:
    local = NodeIndex.of_graphs([{"name": "A", "nodes": []}])
    for known in ("${now:date}", "${now:%Y%m%d}", "${now:%H:%M:%S.%L}", "${now:date}_${now}.md"):
        assert problems(known, local, lambda key: False) == [], known
    (hint,) = problems("${now:%Y%m%d%h%M}", local, lambda key: False)
    assert "malformed reference ${now:%Y%m%d%h%M}" in hint and "holds %h" in hint
    assert "allowed: %Y, %m, %d, %H, %M, %S, %f, %L, %%" in hint


def test_the_host_of_an_address_cannot_be_a_time() -> None:
    check_url_placement("https://example.test/log?at=${now}")
    with pytest.raises(ContextError, match="not in the scheme or the host"):
        check_url_placement("https://${now}.example.test/")


# ── the nodes that read references ───────────────────────────────────


def test_an_if_compares_the_time_of_its_own_evaluation(ticking: Ticking) -> None:
    config = if_config("${now}", "is equal to", "2026-12-03T09:15:00Z", "datetime")
    first = evaluate_if(config, _view())
    assert (first.outcome, first.port) == ("pass", "pass")
    assert first.data is not None and first.data["conditions"][0]["left"] == "2026-12-03T09:15:00Z"
    ticking.advance(seconds=1)
    assert evaluate_if(config, _view()).port == "not_pass"


def test_a_set_node_stores_the_time_it_ran_at(ticking: Ticking) -> None:
    first = run_set({"fields": "started = ${now}"}, _view())
    ticking.advance(hours=1)
    second = run_set({"fields": "started = ${now}"}, _view())
    assert first.variables == {"started": "2026-12-03T09:15:00Z"}
    assert second.variables == {"started": "2026-12-03T10:15:00Z"}


async def test_an_http_node_sends_the_time_in_the_url_the_headers_and_the_body(
    ticking: Ticking, server: int
) -> None:
    result = await run_http(
        {
            "url": f"http://127.0.0.1:{server}/echo?at=${{now}}",
            "method": "POST",
            "headers": "X-At: ${now}",
            "body": '{"at": "${now}"}',
        },
        response_limit_bytes=1024,
        allow_private_networks=True,
        view=_view(),
    )
    assert result.outcome == "pass"
    _, path, headers, body = _Handler.hits[-1]
    assert body == b'{"at": "2026-12-03T09:15:00Z"}'
    assert path == "/echo?at=2026-12-03T09%3A15%3A00Z"  # a value in a URL is percent-encoded
    assert headers["X-At"] == "2026-12-03T09:15:00Z"


def test_an_agent_takes_the_time_through_the_mapping_of_an_input(ticking: Ticking) -> None:
    specs = [{"name": "when", "type": "string"}]
    (state,) = resolve_inputs(specs, {"when": "${now}"}, _view())
    assert (state.state, state.value) == ("mapped", "2026-12-03T09:15:00Z")
    (preview,) = resolve_inputs(specs, {"when": "${now}"}, None)
    assert preview.state == "pending"  # a preview has no run, so no time to show


# ── not in code ──────────────────────────────────────────────────────


def test_the_source_of_a_code_node_is_not_a_setting_that_reads_references() -> None:
    settings = {s.key: s for s in node_type(NodeKind.SCRIPT).settings}
    assert settings["code"].references is None  # the source of the code is never scanned
    assert settings["input_files"].references == "context"  # the settings around it are


async def test_the_source_of_a_code_node_keeps_a_now_as_it_is_written(ticking: Ticking) -> None:
    runtime = _Runtime(_outcome({"output": "ok"}))
    node = _code_node(code="when = '${now}'")
    result = await EXECUTORS[NodeKind.SCRIPT].run(node, Limits(runtime=runtime), _view())
    assert result.outcome == "pass"
    [job] = runtime.jobs
    assert job.code == "when = '${now}'"


# ── the check before publishing ──────────────────────────────────────


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"http_allow_private_networks": True})
    with TestClient(_create_app(settings)) as made:
        yield made


def _codes(client: TestClient, text: str) -> list[tuple[str, str]]:
    action, _ = _action(client, text)
    return [(f["level"], f["code"]) for f in _findings(client, action)]


def test_the_check_before_publishing_accepts_now_and_refuses_a_malformed_one(
    client: TestClient,
) -> None:
    assert _codes(client, "http://example.test/log?at=${now}") == []
    assert _codes(client, "http://example.test/log?at=${now.year}") == [
        ("error", "reference_malformed")
    ]
