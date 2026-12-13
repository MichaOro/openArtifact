"""The recipe ``docs/handbook/recipes-external-api.md``: the page is the configuration. The HTTP node of the application runs for real, its request is
built by the real code and recorded, and the answer of the service is a recorded one: nothing leaves the machine. The test builds the definition
from the blocks of the page, runs it and compares the request, the steps and the comment with the page; the failures the page quotes are
the messages of the application."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from openartifact.config import Settings
from openartifact.engine.error_kinds import kind_for_http_status
from tests.handbook_examples import Block
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_support import (
    FakeHttp,
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    fake_http,
    page,
    reply,
    same,
    secure_client,
    start_and_wait,
    step_data,
    step_output,
)
from tests.helpers import graph_url

STEM = "recipes-external-api"
PATH, TEXT, EXAMPLES = page(STEM)
SPEC: Spec = {
    "Ask": ("set", {}),
    "Fetch": ("http", {}),
    "Parse": ("set", {}),
    "Pick": ("set", {}),
    "Note": ("artifact", {"resource": "Comment"}),
}
BODY = EXAMPLES["answer"].code
KEY = "k-live-123"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with secure_client(migrated_settings) as client:
        assert client.put("/api/secrets/RATES_TOKEN", json={"value": KEY}).status_code in (200, 201)
        yield client


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    status: int = 200,
    body: str = BODY,
    kind: str = "application/json",
) -> FakeHttp:
    def answer(request: httpx.Request, count: int) -> httpx.Response:
        return reply(body, status, kind)

    return fake_http(monkeypatch, answer)


def _pipeline(client: TestClient) -> tuple[Flow, dict[str, Any]]:
    flow = build_definition(client, EXAMPLES["rates"], SPEC, name="Rates")
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["rates-pipeline"], [Stage("Lookup", flow)], {}
    )
    return flow, pipeline


def _block(name: str) -> Block:
    return Block("text", {}, EXAMPLES[name].code, EXAMPLES[name].line)


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2320, "0.5.0")


def test_the_request_the_page_shows_is_the_one_the_node_sends_and_the_values_are_picked_out(
    api: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = _serve(monkeypatch)
    _, pipeline = _pipeline(api)
    made = start_and_wait(api, tmp_path, pipeline, title="Rates")
    (request,) = served.requests
    seen = f"{request.method} {request.url.raw_path.decode()}\nHost: {request.headers['host']}\n"
    seen += (
        f"Accept: {request.headers['accept']}\nAuthorization: {request.headers['authorization']}"
    )
    same(seen, _block("rates-request"), "request", PATH.name)
    assert step_named(made.run, "Fetch")["output"] == BODY
    step_data(made, EXAMPLES["rates"], "Fetch", PATH.name)
    step_output(made, EXAMPLES["rates"], "Pick", PATH.name)
    assert check_flows(api, [Flow(EXAMPLES["rates"], pipeline, {})], made) >= 1


# ── the failures the page quotes ─────────────────────────────────────

FAILED = '"Rates" failed: '
LONG_BODY = BODY[:-1] + ',"history":[' + ",".join(["1.0832"] * 800) + "]}"


@pytest.mark.parametrize(
    ("serve", "reason", "kind"),
    [
        (
            {"status": 401, "body": '{"error":"bad key"}'},
            "HTTP 401 is not an accepted status (200-299)",
            "permission_denied",
        ),
        (
            {"status": 404, "body": "{}"},
            "HTTP 404 is not an accepted status (200-299)",
            "not_found",
        ),
        (
            {"status": 503, "body": "down"},
            "HTTP 503 is not an accepted status (200-299)",
            "unavailable",
        ),
        (
            {"body": "<html><body>Please sign in</body></html>"},
            "Field 'reply' (json): '<html><body>Please sign in</body></html>' is not valid JSON",
            "invalid_input",
        ),
        (
            {"body": '{"base":"EUR","date":"d","rates":{"USD":1.1},"provider":{"name":"x"}}'},
            "Field 'gbp': ${var.reply.rates.GBP}: the variable 'reply' has no 'GBP'",
            "invalid_input",
        ),
    ],
)
def test_the_answers_of_the_service_that_fail_say_what_the_page_says(
    api: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    serve: dict[str, Any],
    reason: str,
    kind: str,
) -> None:
    _serve(monkeypatch, **serve)
    _, pipeline = _pipeline(api)
    made = start_and_wait(api, tmp_path, pipeline, title="Rates", status="failed")
    assert made.run["note"] == FAILED + reason
    failed = [s for s in made.run["node_results"] if s["outcome"] == "fail"]
    assert [s["error_kind"] for s in failed] == [kind]
    assert f"`{reason}`" in TEXT and f"`{kind}`" in TEXT


def test_a_body_over_4_kib_is_parsed_whole_and_the_code_node_context_holds_4_kib(
    api: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch, body=LONG_BODY)
    _, pipeline = _pipeline(api)
    made = start_and_wait(api, tmp_path, pipeline, title="Rates")
    fetch = step_named(made.run, "Fetch")
    assert fetch["outcome"] == "pass" and fetch["output_truncated"] is True, (
        "the list of the run shows an excerpt of 4096 characters of the step"
    )
    assert step_named(made.run, "Parse")["outcome"] == "pass", "the reference is the whole body"
    url = f"/api/tasks/{made.task['id']}/executions/{made.run['execution_id']}"
    context = api.get(url).json()["context"]
    assert context["nodes"]["Fetch"]["truncated"] is True, "the stored context is cut as before"
    assert len(context["vars"]["reply"]["history"]) == 800, "Parse read all of the body"
    full = api.get(f"/api/runs/{made.task['id']}/results").json()
    assert [len(i["output"]) for i in full if i["node_name"] == "Fetch"] == [len(LONG_BODY)]
    assert "`${(Fetch).output}` is the whole body" in TEXT


def test_the_secret_the_header_names_must_be_stored(
    migrated_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch)
    with secure_client(migrated_settings) as bare:
        _, pipeline = _pipeline(bare)
        made = start_and_wait(bare, tmp_path, pipeline, title="Rates", status="failed")
    assert made.run["note"] == FAILED + "Secret RATES_TOKEN does not exist"
    assert step_named(made.run, "Fetch")["error_kind"] == "credentials_missing"
    assert "`Secret RATES_TOKEN does not exist`" in TEXT


@pytest.mark.parametrize(
    ("url", "reason", "kind"),
    [
        (
            "http://192.168.1.20/v1/rates",
            "The address is not allowed (private network address)",
            "refused",
        ),
        ("", "The URL is empty", "invalid_input"),
        (
            "https://api.example.org/v1/${var.nothing}",
            "${var.nothing}: variable 'nothing' is not set",
            "invalid_input",
        ),
        (
            "ftp://files.example.org/rates",
            "Only http and https addresses are allowed",
            "invalid_input",
        ),
    ],
)
def test_the_addresses_the_node_refuses_say_what_the_page_says(
    api: TestClient, tmp_path: Path, url: str, reason: str, kind: str
) -> None:
    flow, pipeline = _pipeline(api)
    fetch = flow.nodes["Fetch"]
    patched = api.patch(
        f"{graph_url(flow.action)}/nodes/{fetch['id']}", json={"config": {"url": url}}
    )
    assert patched.status_code == 200, patched.text
    made = start_and_wait(api, tmp_path, pipeline, title="Rates", status="failed")
    assert made.run["note"] == FAILED + reason
    assert step_named(made.run, "Fetch")["error_kind"] == kind
    assert f"`{reason}`" in TEXT and f"`{kind}`" in TEXT


# ── the other way: a Code node reads the JSON ────────────────────────


def test_a_code_node_reads_the_json_and_calculates(
    api: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch)
    base = EXAMPLES["rates"].settings()
    own = EXAMPLES["rates-code"]
    merged = replace(
        own,
        _settings={
            **{k: v for k, v in base.items() if k.startswith(("Ask.", "Fetch."))},
            **own.settings(),
        },
    )
    spec: Spec = {
        "Ask": ("set", {}),
        "Fetch": ("http", {}),
        "Read": ("script", {}),
        "Note": ("artifact", {"resource": "Comment", "operation": "Add comment"}),
    }
    flow = build_definition(
        api, merged, spec, scripts={"Read": EXAMPLES["read-rates"].code}, name="Rates"
    )
    pipeline = build_recipe_pipeline(api, EXAMPLES["rates-pipeline"], [Stage("Lookup", flow)], {})
    made = start_and_wait(api, tmp_path, pipeline, title="Rates")
    assert check_flows(api, [Flow(own, pipeline, {})], made) == 1


def test_the_statuses_the_page_groups_and_the_secret_that_needs_a_token(client: TestClient) -> None:
    kinds = {
        status: kind_for_http_status(status) for status in (401, 403, 404, 410, 408, 429, 500, 503)
    }
    assert kinds == {
        401: "permission_denied",
        403: "permission_denied",
        404: "not_found",
        410: "not_found",
        408: "unavailable",
        429: "unavailable",
        500: "unavailable",
        503: "unavailable",
    }
    response = client.put("/api/secrets/RATES_TOKEN", json={"value": KEY})
    assert response.status_code == 409 and "OPENARTIFACT_API_TOKEN" in response.json()["detail"]
    assert "without one the application refuses to save it" in TEXT
