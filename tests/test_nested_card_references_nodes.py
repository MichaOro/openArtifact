"""Card #209 follow-up (ADR-114 section 1): a card field that holds `${card.x}` and is named by `${card.field}` in the setting of a node
arrives resolved at the node's real effect, in every node that resolves references: what the fake server receives (HTTP, GitHub), what is
written (the Artifact node, SQLite bound values), what is decided (If, Switch) and what is set (Set). A circle and a depth beyond the limit
fail the step with the clear message. The Execute Command node is the one that does not resolve through: it gets the run's context as data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openartifact.comments.schemas import Author
from openartifact.engine.artifact_runner import ADD, run_artifact
from openartifact.engine.branching import evaluate_if, evaluate_switch
from openartifact.engine.context import (
    REFERENCE_DEPTH_LIMIT,
    NodeIndex,
    RunContext,
    RunView,
    bind_inputs,
    build_outputs,
)
from openartifact.engine.fields import run_set
from openartifact.engine.github_runner import run_github
from openartifact.engine.http_runner import run_http
from openartifact.engine.sqlite_runner import application_source, run_sqlite
from tests.github_support import TOKEN, FakeGithub, github
from tests.helpers import condition, if_config, tree
from tests.test_artifact_node import _Gateway
from tests.test_http_runner import _Handler, server
from tests.test_sqlite_node import db

__all__ = ["db", "github", "server"]  # fixtures, used by name

#: The card of the owner's case: `prompt` holds a reference to `repository`.
CARD = {
    "number": 98,
    "title": "T",
    "repository": "acme/tool",
    "prompt": "Search the repo: ${card.repository}",
    "slug": "tool",
    "segment": "${card.slug}",
    "broken": "see ${card.missing}",
}


def _view(**card: Any) -> RunView:
    return RunView(RunContext.initial({**CARD, **card}), NodeIndex(), "task-1", "exec-1")


async def _http(server: int, **config: Any) -> list[tuple[str, str, dict[str, str], bytes]]:
    before = len(_Handler.hits)
    result = await run_http(
        {"method": "POST", **config},
        response_limit_bytes=1024 * 1024,
        allow_private_networks=True,
        view=_view(),
    )
    assert result.outcome == "pass", result.reason
    return _Handler.hits[before:]


async def test_the_http_node_sends_the_url_the_header_and_the_body_resolved_through_the_card(
    server: int,
) -> None:
    (hit,) = await _http(
        server,
        url=f"http://127.0.0.1:{server}/items/${{card.segment}}?q=${{card.prompt}}",
        headers="X-Task: ${card.prompt}",
        body="body ${card.prompt}",
    )
    assert hit[0] == "POST"
    # the URL's path and query: the nested value is percent-encoded once, as every value put into a URL
    assert hit[1] == "/items/tool?q=Search%20the%20repo%3A%20acme%2Ftool"
    assert hit[2]["X-Task"] == "Search the repo: acme/tool"
    assert hit[3] == b"body Search the repo: acme/tool"


async def test_the_http_node_fails_with_the_circle_named_and_sends_nothing(server: int) -> None:
    before = len(_Handler.hits)
    result = await run_http(
        {"url": f"http://127.0.0.1:{server}/x", "body": "${card.a}"},
        response_limit_bytes=1024,
        allow_private_networks=True,
        view=_view(a="x ${card.b}", b="y ${card.a}"),
    )
    assert result.outcome == "fail"
    assert "circular reference: ${card.a} -> ${card.b} -> ${card.a}" in (result.reason or "")
    assert len(_Handler.hits) == before


async def test_the_http_node_fails_beyond_the_depth_and_sends_nothing(server: int) -> None:
    chain = {f"f{n}": f"${{card.f{n + 1}}}" for n in range(REFERENCE_DEPTH_LIMIT + 2)}
    before = len(_Handler.hits)
    result = await run_http(
        {"url": f"http://127.0.0.1:{server}/x", "headers": "X: ${card.f0}"},
        response_limit_bytes=1024,
        allow_private_networks=True,
        view=_view(**chain),
    )
    assert result.outcome == "fail"
    assert f"deeper than {REFERENCE_DEPTH_LIMIT} levels" in (result.reason or "")
    assert len(_Handler.hits) == before


async def test_the_github_node_asks_for_the_repository_and_the_number_the_fields_lead_to(
    github: FakeGithub,
) -> None:
    view = _view(target="${card.owner}/tool", owner="acme", pr="${card.nine}", nine="9")
    result = await run_github(
        {
            "operation": "Get review",
            "repository": "${card.target}",
            "number": "${card.pr}",
            "review_id": "77",
            "api_url": github.url,
            "timeout_seconds": 5,
        },
        token=TOKEN,
        view=view,
        operator_allows_private=True,
        response_limit_bytes=1024 * 1024,
    )
    assert result.outcome == "pass", result.reason
    assert [h.route for h in github.hits] == ["/repos/acme/tool/pulls/9/reviews/77"]


async def test_the_artifact_node_writes_the_comment_with_the_field_resolved_through() -> None:
    gateway = _Gateway()
    result = await run_artifact(
        {"operation": ADD, "text": "Please: ${card.prompt}"},
        node_name="Notify", view=_view(), gateway=gateway, author_factory=Author,
    )  # fmt: skip
    assert result.outcome == "pass"
    assert [body for _, body, _ in gateway.added] == ["Please: Search the repo: acme/tool"]


def test_set_stores_the_variable_resolved_through_the_card() -> None:
    result = run_set({"fields": "task = ${card.prompt}"}, _view())
    assert result.outcome == "pass"
    assert result.variables == {"task": "Search the repo: acme/tool"}


def test_a_set_node_whose_field_is_a_circle_fails_with_the_field_named() -> None:
    result = run_set({"fields": "task = ${card.a}"}, _view(a="${card.b}", b="${card.a}"))
    assert result.outcome == "fail"
    assert "Field 'task': ${card.a}: circular reference" in (result.reason or "")


def test_if_compares_the_value_the_fields_lead_to() -> None:
    config = if_config("${card.prompt}", "equals", "Search the repo: ${card.repository}")
    assert evaluate_if(config, _view()).port == "pass"  # both sides read through
    other = if_config("${card.prompt}", "equals", "Search the repo: ${card.repository}!")
    assert evaluate_if(other, _view()).port == "not_pass"


def test_if_with_a_circle_is_an_error_of_the_node_with_the_reason() -> None:
    result = evaluate_if(
        if_config("${card.a}", "equals", "x"),
        _view(a="${card.b}", b="${card.a}"),
    )
    assert result.port == "fail" and "circular reference" in (result.reason or "")


def test_switch_matches_on_the_value_the_fields_lead_to() -> None:
    rule = tree(condition("${card.prompt}", "equals", "Search the repo: ${card.repository}"))
    result = evaluate_switch({"rules": [{"name": "", "conditions": rule}]}, _view())
    assert result.outcome == "pass" and result.data is not None
    assert result.data["cases"][0]["conditions"][0]["left"] == "Search the repo: acme/tool"
    assert result.data["matched"] == "case_1"


async def test_sqlite_binds_the_value_the_fields_lead_to(db: Path) -> None:
    result = await run_sqlite(
        {
            "query": "SELECT title FROM v_guard_artifacts WHERE title = ?1",
            "values": "${card.wanted}",
            "timeout_seconds": 5,
        },
        {"app": application_source(db)},
        view=_view(wanted="${card.name}", name="Card one"),
    )
    assert result.outcome == "pass", result.reason
    assert result.data is not None and result.data["rows"] == [{"title": "Card one"}]


async def test_the_code_node_gets_the_context_as_data_and_does_not_resolve_through() -> None:
    """By design (ADR-114): the script is not a text with references; it reads the run's context, whose card fields are what the card
    holds. The dump carries the field as written."""
    dumped = json.loads(_view().dumps())
    assert dumped["card"]["prompt"] == "Search the repo: ${card.repository}"


def test_the_inputs_an_action_node_maps_are_resolved_through_the_card() -> None:
    declared = [{"name": "task", "type": "text", "required": True}]
    node = {"config": {"input_values": {"task": "${card.prompt}"}}}
    assert bind_inputs(node, "Search", declared, _view()) == {"task": "Search the repo: acme/tool"}


def test_the_outputs_of_an_action_are_resolved_through_the_card() -> None:
    declared = [{"name": "answer", "type": "text", "required": True, "value": "${card.prompt}"}]
    assert build_outputs(declared, _view()) == {"answer": "Search the repo: acme/tool"}


async def test_an_unresolvable_name_inside_a_field_is_sent_as_written_by_the_http_node(
    server: int,
) -> None:
    """Open question of ADR-114 (the warning exists for the agent node only): a field that holds `${card.missing}` for a name the card
    does not have reaches the request as that text, silently. This pins today's behaviour so that a decision to warn changes it knowingly.
    A name written in the setting itself (`${card.missing}` there) fails the node instead."""
    (hit,) = await _http(
        server, url=f"http://127.0.0.1:{server}/x", headers="X-Task: ${card.broken}"
    )
    assert hit[2]["X-Task"] == "see ${card.missing}"


async def test_an_unknown_name_in_the_setting_itself_fails_the_http_node(server: int) -> None:
    result = await run_http(
        {"url": f"http://127.0.0.1:{server}/x", "body": "${card.missing}"},
        response_limit_bytes=1024,
        allow_private_networks=True,
        view=_view(),
    )
    assert result.outcome == "fail" and 'the artifact has no field "missing"' in (
        result.reason or ""
    )
