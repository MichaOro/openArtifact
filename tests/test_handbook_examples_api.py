"""The chapter 20 of the handbook (``api*.md``): its front matter follows the contract, and what the pages say about tokens, open mode, the checks of a
request, the calls for cards, lanes, comments, runs and executions, the statuses with their bodies, the generated reference and the MCP server is what the
application does. The examples are the real requests: each ``curl`` command of a page is run (by the test client) and the answer it shows is the real one.
No real model and no network."""

from __future__ import annotations

import json
import re
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.tool_slot import BOARD_SPECS
from openartifact.api import mcp as mcp_tools
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import stop_switch
from tests.handbook_examples import check_page
from tests.helpers import build_pipeline, graph_url, slow_pipeline, wait_for_run, wait_until

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
PAGES = {
    "api": 2000,
    "api-access": 2010,
    "api-cards": 2020,
    "api-runs": 2030,
    "api-errors": 2040,
    "api-reference": 2050,
    "api-mcp": 2060,
    "api-mcp-tools": 2070,
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
ALL = "\n".join(TEXTS.values())
TOKEN = "api-token-" + "x7Qz9" * 8
SECRET_KEY = "k" * 20 + "Qw3rty" * 4
BEARER = {"Authorization": f"Bearer {TOKEN}"}
MCP_HEADERS = {**BEARER, "Accept": "application/json, text/event-stream"}
UNAUTHORIZED = "Sign in or send the API token as 'Authorization: Bearer <token>'"
NO_TOKEN = "The API token is not configured (set OPENARTIFACT_API_TOKEN)"
OPERATOR = "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not"
STOPPED = (
    "The emergency stop is on: pipeline processing is stopped. Switch it off to start executions."
)


def says(page: str, *texts: str) -> None:
    """Every text is on the page, word for word."""
    for text in texts:
        assert text in TEXTS[page], f"{page}: {text!r}"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a token and room for one execution at a time (so that a second start is queued), called with the token."""
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": SECRET_KEY, "max_concurrent_runs": 1}
    )
    with TestClient(_create_app(settings), headers=BEARER) as c:
        yield c


@pytest.fixture
def anonymous(api: TestClient) -> TestClient:
    """A client of the same application that sends no header at all."""
    return TestClient(api.app)


def section(pattern: str, page: str) -> str:
    """The text of the page that the pattern finds (it must find it)."""
    found = re.search(pattern, TEXTS[page], re.S)
    assert found is not None, pattern
    return found.group(1)


def curl(method: str, path: str, body: dict[str, Any] | None = None, *extra: str) -> str:
    """The command of the page for a request: the text the page shows, so that the page and the request cannot differ."""
    if method == "GET":
        return f'curl -s -H "Authorization: Bearer $TOKEN" $OA{path}'
    if body is None:
        return f'curl -s -X {method} $OA{path} -H "Authorization: Bearer $TOKEN"'
    lines = [
        f"curl -s -X {method} $OA{path}",
        '  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json"',
        *[f'  -H "{header}"' for header in extra],
        f"  -d '{json.dumps(body)}'",
    ]
    return " \\\n".join(lines)


def shown(
    api: TestClient,
    page: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *extra: str,
    status: int | None = None,
) -> Any:
    """Make the request of the page's command, check that the page shows that command, and return the response."""
    assert curl(method, path, body, *extra) in TEXTS[page], curl(method, path, body, *extra)
    headers = dict(h.split(": ", 1) for h in extra)
    response = api.request(method, path, json=body, headers=headers)
    if status is not None:
        assert response.status_code == status, response.text
    return response


def excerpt(answer: dict[str, Any], *keys: str) -> str:
    return json.dumps({k: answer[k] for k in keys})


# ── the pages ────────────────────────────────────────────────────────


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    for name, order in PAGES.items():
        meta = check_page(HANDBOOK / f"{name}.md")
        assert (meta["id"], meta["order"], meta["since"]) == (name, order, "0.1.0")
    for name in PAGES:
        if name != "api":
            assert f"({name}.md)" in TEXTS["api"], name


# ── getting in ───────────────────────────────────────────────────────


def test_a_call_without_the_token_or_with_a_wrong_one_is_401_with_the_text_of_the_page(
    api: TestClient, anonymous: TestClient
) -> None:
    for headers in ({}, {"Authorization": "Bearer nope"}):
        for path in ("/api/v1/lanes", "/openapi.json"):
            response = anonymous.get(path, headers=headers)
            assert (response.status_code, response.json()) == (401, {"detail": UNAUTHORIZED})
            assert response.headers["www-authenticate"] == "Bearer"
    mcp = anonymous.post(
        "/mcp",
        headers={"Accept": MCP_HEADERS["Accept"]},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert (mcp.status_code, mcp.json()) == (401, {"detail": UNAUTHORIZED})
    says("api-access", UNAUTHORIZED, "WWW-Authenticate: Bearer")
    assert api.get("/api/v1/lanes").status_code == 200
    # a session cookie is the browser's: /api/v1 takes the bearer header only
    signed_in = anonymous.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
    assert signed_in.status_code == 303
    assert anonymous.get("/api/lanes").status_code == 200  # the browser interface takes the cookie
    assert anonymous.get("/api/v1/lanes").status_code == 401
    says("api-access", "**`/api/v1` and `/mcp` take the bearer header only.**")


def test_the_environment_token_has_at_least_32_characters() -> None:
    problems = Settings(api_token="short", secret_key=SECRET_KEY).security_problems()
    assert any("OPENARTIFACT_API_TOKEN must have at least 32 characters" in p for p in problems)
    assert not Settings(api_token=TOKEN, secret_key=SECRET_KEY).security_problems()
    says("api-access", "**at least 32 characters**")


def test_open_mode_opens_the_pages_and_refuses_the_integration_interface_and_the_server(
    migrated_settings: Settings,
) -> None:
    with TestClient(
        _create_app(migrated_settings.model_copy(update={"api_token": "", "allowed_hosts": ""})),
        base_url="http://localhost",
    ) as c:
        assert c.get("/api/lanes").status_code == 200  # the browser interface is open
        refused = c.get("/api/v1/lanes")
        assert (refused.status_code, refused.json()) == (401, {"detail": NO_TOKEN})
        mcp = c.post(
            "/mcp",
            headers={"Accept": MCP_HEADERS["Accept"]},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert (mcp.status_code, mcp.json()) == (401, {"detail": NO_TOKEN})
        # only the names of this machine are answered
        assert c.get("/api/lanes", headers={"Host": "evil.example"}).text == "Invalid host header"
        assert c.get("/api/lanes", headers={"Host": "localhost:2909"}).status_code == 200
        assert c.get("/api/lanes", headers={"Host": "127.0.0.1"}).status_code == 200
        assert c.get("/api/lanes", headers={"Host": "[::1]:2909"}).status_code == 200
        made = c.post("/api/credentials/internal", json={"type": "api_access_token", "name": "x"})
        assert (made.status_code, made.json()["detail"]) == (
            409,
            "Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token",
        )
    says(
        "api-access",
        NO_TOKEN,
        "Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token",
        "`localhost`, `127.0.0.1` and `[::1]`",
    )
    says("api-errors", NO_TOKEN)
    says("api-mcp", NO_TOKEN)
    # an installation that listens on a network without a token does not start
    problem = Settings(api_token="", host="0.0.0.0").open_network_problem()
    assert problem is not None and "OPENARTIFACT_ALLOW_OPEN_NETWORK=true" in problem
    assert Settings(api_token="", host="localhost").open_network_problem() is None
    says("api-access", "OPENARTIFACT_ALLOW_OPEN_NETWORK=true")


def test_the_allowed_hosts_check(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(
        update={
            "api_token": TOKEN,
            "secret_key": SECRET_KEY,
            "allowed_hosts": "oa.example.test, *.apps.example.test",
        }
    )
    with TestClient(_create_app(settings), headers=BEARER) as c:
        ok = c.get("/api/v1/lanes", headers={"Host": "oa.example.test"})
        assert ok.status_code == 200
        assert (
            c.get("/api/v1/lanes", headers={"Host": "x.apps.example.test:2909"}).status_code == 200
        )
        refused = c.get("/api/v1/lanes", headers={"Host": "evil.example"})
        assert (refused.status_code, refused.text) == (400, "Invalid host header")
        assert refused.headers["content-type"].startswith("text/plain")
        assert (
            c.get("/api/v1/lanes", headers={"Host": "127.0.0.1"}).status_code == 400
        )  # an address needs to be listed too
        assert c.get("/health", headers={"Host": "evil.example"}).status_code == 200
    says("api-access", "`Invalid host header`", "`/health` is open under any host name")
    says("api-errors", "Invalid host header")


def test_with_a_token_and_no_list_every_host_is_accepted(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": SECRET_KEY, "allowed_hosts": ""}
    )
    with TestClient(_create_app(settings), headers=BEARER) as c:
        assert c.get("/api/v1/lanes", headers={"Host": "anything.example"}).status_code == 200
    says("api-access", "With the list **empty and a token set**, every host is accepted")


def test_access_tokens_have_two_types_a_name_and_are_shown_once(
    api: TestClient, anonymous: TestClient
) -> None:
    made = api.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "ci", "expires_in_seconds": 3600},
    )
    assert made.status_code == 201
    api_token = made.json()["token"]
    assert api_token.startswith("oa_")
    again = api.get(f"/api/credentials/{made.json()['credential']['id']}")
    assert api_token not in again.text  # shown once: only a hash is kept
    mcp_token = api.post(
        "/api/credentials/internal", json={"type": "mcp_access_token", "name": "agent"}
    ).json()["token"]
    types = {t["id"]: t["label"] for t in api.get("/api/credentials/types").json()}
    assert (types["api_access_token"], types["mcp_access_token"]) == (
        "API access token",
        "MCP access token",
    )
    says("api-access", "**API access token**", "**MCP access token**", "oa_...")
    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    as_api = {"Authorization": f"Bearer {api_token}"}
    as_mcp = {"Authorization": f"Bearer {mcp_token}"}
    assert anonymous.get("/api/v1/lanes", headers=as_api).status_code == 200
    assert (
        anonymous.post(
            "/mcp", headers={**as_api, "Accept": MCP_HEADERS["Accept"]}, json=listing
        ).status_code
        == 200
    )
    on_v1 = anonymous.get("/api/v1/lanes", headers=as_mcp)
    assert (on_v1.status_code, on_v1.json()) == (
        401,
        {"detail": UNAUTHORIZED},
    )  # an MCP token opens the server only
    assert (
        anonymous.post(
            "/mcp", headers={**as_mcp, "Accept": MCP_HEADERS["Accept"]}, json=listing
        ).status_code
        == 200
    )
    # the name of the token is the author, only the environment token may give another one
    card = api.post("/api/v1/artifacts", json={"title": "Card"}).json()
    path = f"/api/v1/artifacts/{card['number']}/comments"
    named = anonymous.post(path, json={"body": "x", "author": "Robot"}, headers=as_api).json()
    assert (named["author_kind"], named["author"]) == ("api", "ci")
    assert api.post(path, json={"body": "x", "author": "Robot"}).json()["author"] == "Robot"
    assert api.post(path, json={"body": "x"}).json()["author"] == "api"
    says(
        "api-access",
        "a comment made with the token named `ci` has the author `ci`",
        "Only the environment token may give another `author`",
    )
    # what only the operator may do
    refused = anonymous.put("/api/v1/secrets/KEY", json={"value": "v"}, headers=as_api)
    assert (refused.status_code, refused.json()) == (403, {"detail": OPERATOR})
    assert api.put("/api/v1/secrets/KEY", json={"value": "v"}).status_code == 201
    says("api-access", OPERATOR)
    says("api-errors", OPERATOR)
    # revoked: refused like a wrong token
    credential = made.json()["credential"]["id"]
    assert api.post(f"/api/credentials/{credential}/revoke").status_code == 200
    assert anonymous.get("/api/v1/lanes", headers=as_api).status_code == 401
    says("api-access", "A token that has run out or was revoked is answered with 401")


def test_the_checks_of_a_request_have_the_texts_of_the_page(api: TestClient) -> None:
    too_large = api.post(
        "/api/v1/artifacts",
        content=b"{" + b" " * (8 * 1024 * 1024 + 10) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert (too_large.status_code, too_large.text) == (413, "The request is too large")
    assert too_large.headers["content-type"].startswith("text/plain")
    wrong = api.post("/api/v1/artifacts", content="title=x", headers={"Content-Type": "text/plain"})
    assert (wrong.status_code, wrong.json()) == (
        415,
        {"detail": "Send the body as application/json"},
    )
    site = api.post(
        "/api/v1/artifacts", json={"title": "x"}, headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert (site.status_code, site.json()) == (403, {"detail": "Cross-site request refused"})
    origin = api.post(
        "/api/v1/artifacts", json={"title": "x"}, headers={"Origin": "http://evil.example"}
    )
    assert (origin.status_code, origin.json()) == (403, {"detail": "Cross-origin request refused"})
    assert Settings.model_fields["max_request_bytes"].default == 8 * 1024 * 1024
    for page in ("api-access", "api-errors"):
        says(
            page,
            "The request is too large",
            "Send the body as application/json",
            "Cross-site request refused",
            "Cross-origin request refused",
        )


# ── cards, lanes and comments ────────────────────────────────────────


def test_the_lanes_have_the_calls_and_messages_of_the_page(api: TestClient) -> None:
    lanes = api.get("/api/v1/lanes").json()
    assert [lane["title"] for lane in lanes] == ["Backlog", "In Progress", "Done"]
    assert set(lanes[0]) == {
        "id",
        "title",
        "position",
        "hue",
        "style",
        "artifact_count",
        "deletable",
        "collapsed",
        "meaning",
    }
    duplicate = api.post("/api/v1/lanes", json={"title": "Done"})
    assert (duplicate.status_code, duplicate.json()["detail"]) == (
        422,
        'Another lane is already called "Done".',
    )
    style = api.put("/api/v1/lanes/Done", json={"style": "weird"})
    assert style.json()["detail"] == "Unknown style 'weird'. Valid styles: normal, finished"
    order = api.post("/api/v1/lanes/order", json={"lanes": ["Done", "Backlog"]})
    assert order.json()["detail"] == "Every lane must be named exactly once; missing: In Progress."
    assert api.post("/api/v1/lanes", json={"title": "x" * 41}).status_code == 422
    unknown = api.post("/api/v1/artifacts", json={"title": "x", "status": "Nowhere"})
    assert (unknown.status_code, unknown.json()["detail"]) == (
        422,
        "Unknown lane 'Nowhere'. Lanes: Backlog, In Progress, Done",
    )
    for lane in (
        'Another lane is already called "Done".',
        "Unknown style 'weird'. Valid styles: normal, finished",
        "Every lane must be named exactly once; missing: In Progress.",
    ):
        assert lane in TEXTS["api-cards"]
    says("api-cards", "Unknown lane 'Nowhere'. Lanes: Backlog, In Progress, Done")
    card = api.post("/api/v1/artifacts", json={"title": "Busy"}).json()
    held = api.delete("/api/v1/lanes/Backlog")
    assert (held.status_code, held.json()["detail"]) == (
        409,
        "A lane can only be deleted when it contains no artifacts.",
    )
    assert card["lane_name"] == "Backlog"
    says("api-cards", "A lane can only be deleted when it contains no artifacts.")
    says("api-errors", "A lane can only be deleted when it contains no artifacts.")


def test_a_card_from_start_to_finish_is_the_example_of_the_page(api: TestClient) -> None:
    lanes = shown(
        api, "api-cards", "POST", "/api/v1/lanes", {"title": "Checking"}, status=201
    ).json()
    assert (
        excerpt(lanes[-1], "title", "position", "style", "artifact_count", "deletable")
        in TEXTS["api-cards"]
    )
    body = {
        "title": "Check the release notes",
        "body": "Notes for ${card.title}",
        "status": "Checking",
    }
    key = "Idempotency-Key: notes-1"
    first = shown(api, "api-cards", "POST", "/api/v1/artifacts", body, key, status=201).json()
    keys = ("number", "title", "body", "body_resolved", "lane_name", "state_name", "created_by")
    assert excerpt(first, *keys) in TEXTS["api-cards"]
    again = api.post("/api/v1/artifacts", json=body, headers={"Idempotency-Key": "notes-1"})
    assert again.json()["id"] == first["id"] and len(api.get("/api/v1/artifacts").json()) == 1
    other = api.post(
        "/api/v1/artifacts", json={"title": "Other"}, headers={"Idempotency-Key": "notes-1"}
    )
    assert (other.status_code, other.json()["detail"]) == (
        422,
        "This idempotency key was used for another request",
    )
    says(
        "api-cards",
        "This idempotency key was used for another request",
        "A key is kept for 24 hours",
    )
    moved = shown(
        api, "api-cards", "PATCH", "/api/v1/artifacts/1", {"status": "Done"}, status=200
    ).json()
    assert moved["lane_name"] == "Done"
    comment = shown(
        api, "api-cards", "POST", "/api/v1/artifacts/1/comments", {"body": "Checked."}, status=201
    ).json()
    assert (
        excerpt(comment, "body", "author_kind", "author", "kind", "editable") in TEXTS["api-cards"]
    )
    assert curl("GET", "/api/v1/artifacts/1") in TEXTS["api-cards"]
    read = api.get("/api/v1/artifacts/1").json()
    assert (
        read["lane_name"] == "Done"
        and 'The card now has `"lane_name": "Done"`.' in TEXTS["api-cards"]
    )
    # the keys the page names for a card, a list and a comment are the real ones
    for key_name in re.findall(
        r"`([a-z_]+)`",
        section(r"\*\*The answer\*\* is the card:(.*?)\n\n", "api-cards"),
    ):
        if key_name not in ("null", "api"):
            assert key_name in read, key_name
    listed = api.get("/api/v1/artifacts")
    assert set(listed.json()[0]) == set(read) and listed.headers["x-total-count"] == "1"
    assert set(comment) >= {
        "id",
        "task_id",
        "body",
        "author_kind",
        "author",
        "execution_id",
        "kind",
        "editable",
        "deletable",
    }
    assert api.get("/api/v1/artifacts/1/comments").json()[0]["body"] == "Checked."


def test_the_bodies_of_a_create_and_a_change_are_the_keys_of_the_page(api: TestClient) -> None:
    created = api.post("/api/v1/artifacts", json={"title": "x", "nope": 1})
    assert created.status_code == 422 and created.json()["detail"][0]["type"] == "extra_forbidden"
    missing = api.post("/api/v1/artifacts", json={})
    assert (
        missing.json()
        == {
            "detail": [
                {"type": "missing", "loc": ["body", "title"], "msg": "Field required", "input": {}}
            ]
        }
        or missing.json()["detail"][0]["msg"] == "Field required"
    )
    assert api.post("/api/v1/artifacts", json={"title": "x" * 256}).status_code == 422
    assert (
        api.post("/api/v1/artifacts", json={"title": "x" * 255, "body": "y" * 100_000}).status_code
        == 201
    )
    assert (
        api.post("/api/v1/artifacts", json={"title": "x", "body": "y" * 100_001}).status_code == 422
    )
    says("api-cards", "up to 255 characters", "up to 100,000 characters")
    card = api.post("/api/v1/artifacts", json={"title": "Card"}).json()
    empty = api.patch(f"/api/v1/artifacts/{card['number']}", json={})
    assert "At least one field to change is required" in empty.json()["detail"][0]["msg"]
    says("api-cards", "At least one field to change is required")
    assert api.get("/api/v1/artifacts/999").json() == {"detail": "Artifact not found"}
    says("api-cards", "Artifact not found")
    assert (
        api.post(f"/api/v1/artifacts/{card['number']}/comments", json={"body": ""}).status_code
        == 422
    )
    assert (
        "A comment cannot be empty"
        in api.post(f"/api/v1/artifacts/{card['number']}/comments", json={"body": ""}).text
    )
    says("api-cards", "A comment cannot be empty")
    assert api.delete(f"/api/v1/artifacts/{card['number']}").status_code == 204
    # only the writer changes a comment
    other = api.post("/api/v1/artifacts", json={"title": "Other"}).json()
    comment = api.post(
        f"/api/v1/artifacts/{other['number']}/comments", json={"body": "mine"}
    ).json()
    token = api.post(
        "/api/credentials/internal", json={"type": "api_access_token", "name": "ci"}
    ).json()["token"]
    stranger = TestClient(api.app).patch(
        f"/api/v1/artifacts/{other['number']}/comments/{comment['id']}",
        json={"body": "yours"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert stranger.status_code == 403 and stranger.json()["code"] == "not_editable"
    says("api-errors", '"code": "not_editable"')


# ── runs and executions ──────────────────────────────────────────────


def _publish(api: TestClient, flow: dict[str, Any]) -> None:
    assert api.post(f"{graph_url(flow)}/publish", json={"acknowledge": True}).status_code == 200


def test_a_pipeline_is_started_followed_and_read_as_the_page_shows(api: TestClient) -> None:
    flow = build_pipeline(api, stages=1, name="Flow")
    _publish(api, flow)
    pipelines = shown(api, "api-runs", "GET", "/api/v1/pipelines", status=200).json()
    page_pipeline = json.dumps(
        [
            {
                "name": pipelines[0]["name"],
                "slug": pipelines[0]["slug"],
                "stages": [
                    {
                        "name": pipelines[0]["stages"][0]["name"],
                        "actions": [{"name": pipelines[0]["stages"][0]["actions"][0]["name"]}],
                    }
                ],
            }
        ]
    )
    assert page_pipeline in TEXTS["api-runs"]
    assert set(pipelines[0]["stages"][0]) == {"id", "kind", "name", "first_action_id", "actions"}
    card = api.post("/api/v1/artifacts", json={"title": "Job", "pipeline_id": flow["id"]}).json()
    assert card["number"] == 1
    started = shown(api, "api-runs", "POST", "/api/v1/artifacts/1/run", status=201).json()
    assert started["status"] == "running"
    assert (
        excerpt(started, "status", "started_by", "dry_run", "execution_number", "queue_position")
        in TEXTS["api-runs"]
    )
    for key in re.findall(
        r"`([a-z_]+)`",
        section(r"\*\*The answer\*\* is the run: (.*?)\.\n", "api-runs"),
    ):
        if key != "api":
            assert key in started, key
    wait_for_run(api, card, "done")
    assert curl("GET", "/api/v1/artifacts/1/run") in TEXTS["api-runs"]
    run = api.get("/api/v1/artifacts/1/run").json()
    assert run["status"] == "done" and run["execution_id"] == started["execution_id"]
    executions = api.get("/api/v1/artifacts/1/executions").json()
    assert executions["total"] == 1
    assert (
        excerpt(
            executions["items"][0],
            "number",
            "status",
            "started_by",
            "dry_run",
            "pipeline_name",
            "pipeline_version",
        )
        in TEXTS["api-runs"]
    )
    assert api.get("/api/v1/artifacts/1/run/results").json() == []
    one = api.get(f"/api/v1/artifacts/1/executions/{started['execution_id']}").json()
    assert {"steps", "context"} <= set(one)
    for suffix in ("context", "flow", "position"):
        assert (
            api.get(
                f"/api/v1/artifacts/1/executions/{started['execution_id']}/{suffix}"
            ).status_code
            == 200
        )
    # the list of all executions, with a filter
    page = api.get(
        "/api/v1/executions", params={"status": "done", "started_by": "api", "limit": 5}
    ).json()
    assert {"items", "next_cursor", "total", "summary"} <= set(page) and page["total"] == 1
    assert api.get("/api/v1/executions", params={"status": "nonsense"}).status_code == 422
    assert api.get("/api/v1/executions", params={"limit": 201}).status_code == 422
    # a rerun starts the same card again with the published version
    rerun = api.post(f"/api/v1/executions/{started['execution_id']}/rerun")
    assert rerun.status_code == 201 and rerun.json()["started_by"] == "api"
    says("api-runs", "`started_by`", "limit` (1 to 200, default 50)")


def test_a_dry_run_through_the_run_call_changes_nothing(api: TestClient) -> None:
    flow = build_pipeline(api, stages=1, name="Flow")
    _publish(api, flow)
    card = api.post("/api/v1/artifacts", json={"title": "Job", "pipeline_id": flow["id"]}).json()
    dry = api.post(f"/api/v1/artifacts/{card['number']}/run", json={"dry_run": True})
    assert dry.status_code == 201 and dry.json()["dry_run"] is True
    wait_for_run(api, card, "done")
    inputs = api.post(f"/api/v1/artifacts/{card['number']}/run", json={"inputs": {"a": 1}})
    assert (inputs.status_code, inputs.json()["detail"]) == (
        422,
        "inputs and version are for a dry run",
    )
    graph = api.post(f"/api/v1/graphs/{flow['id']}/dry-run", json={"task_id": str(card["number"])})
    assert graph.status_code == 201 and graph.json()["dry_run"] is True
    says("api-runs", "`dry_run`", "`definition_id`", "/api/v1/graphs/{ref}/dry-run")


def test_the_queue_the_conflicts_and_the_stop_have_the_texts_of_the_page(api: TestClient) -> None:
    slow = slow_pipeline(api, seconds=20)
    _publish(api, slow)
    first = api.post("/api/v1/artifacts", json={"title": "One", "pipeline_id": slow["id"]}).json()
    second = api.post("/api/v1/artifacts", json={"title": "Two", "pipeline_id": slow["id"]}).json()
    bare = api.post("/api/v1/artifacts", json={"title": "Bare"}).json()
    assert api.post(f"/api/v1/artifacts/{first['number']}/run").status_code == 201
    queued = api.post(f"/api/v1/artifacts/{second['number']}/run")
    assert queued.status_code == 202
    assert (queued.json()["status"], queued.json()["queue_position"], queued.json()["note"]) == (
        "queued",
        1,
        "Queued: position 1",
    )
    again = api.post(f"/api/v1/artifacts/{second['number']}/run")
    assert (again.status_code, again.json()) == (
        409,
        {"detail": "The artifact is already queued", "code": "queued"},
    )
    busy = api.post(f"/api/v1/artifacts/{first['number']}/run")
    assert (busy.status_code, busy.json()) == (
        409,
        {"detail": "The artifact is already being processed"},
    )
    assert api.patch(f"/api/v1/artifacts/{first['number']}", json={"status": "Done"}).json() == {
        "detail": "The artifact is being processed"
    }
    assert api.delete(f"/api/v1/artifacts/{first['number']}").json() == {
        "detail": "The artifact is being processed"
    }
    no_pipeline = api.post(f"/api/v1/artifacts/{bare['number']}/run")
    assert (no_pipeline.status_code, no_pipeline.json()) == (
        422,
        {"detail": "Choose a pipeline first"},
    )
    never = api.get(f"/api/v1/artifacts/{bare['number']}/run")
    assert (never.status_code, never.json()) == (
        404,
        {"detail": "The artifact was never processed"},
    )
    assert api.get(f"/api/v1/artifacts/{bare['number']}/run/results").json() == {
        "detail": "The artifact was never processed"
    }
    cancelled = api.post(f"/api/v1/artifacts/{second['number']}/run/stop").json()
    assert (cancelled["status"], cancelled["note"]) == ("stopped", "Cancelled while queued")
    stopped = api.post(f"/api/v1/artifacts/{first['number']}/run/stop")
    assert (stopped.status_code, stopped.json()["status"]) == (200, "stopped")
    idle = api.post(f"/api/v1/artifacts/{first['number']}/run/stop")
    assert (idle.status_code, idle.json()) == (
        409,
        {"detail": "The artifact is not being processed"},
    )
    for text in (
        "Queued: position 1",
        "Cancelled while queued",
        "The artifact is already queued",
        "The artifact is already being processed",
        "The artifact is being processed",
        "Choose a pipeline first",
        "The artifact was never processed",
        "The artifact is not being processed",
    ):
        assert text in ALL, text
    says("api-runs", "OPENARTIFACT_MAX_CONCURRENT_RUNS", "status **202**")
    assert Settings.model_fields["max_concurrent_runs"].default == 8


def test_the_emergency_stop_refuses_a_start_with_the_code_stopped(api: TestClient) -> None:
    flow = build_pipeline(api, stages=1, name="Flow")
    _publish(api, flow)
    card = api.post("/api/v1/artifacts", json={"title": "Job", "pipeline_id": flow["id"]}).json()
    assert api.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    assert api.put("/api/settings/stop", json={"active": True}).status_code == 200
    refused = api.post(f"/api/v1/artifacts/{card['number']}/run")
    assert (refused.status_code, refused.json()) == (409, {"detail": STOPPED, "code": "stopped"})
    assert stop_switch.MESSAGE == STOPPED
    api.put("/api/settings/stop", json={"active": False})
    says("api-runs", STOPPED, '"code": "stopped"')
    says("api-errors", STOPPED)


# ── the statuses ─────────────────────────────────────────────────────


def test_the_two_shapes_of_a_422_and_the_other_bodies_of_the_errors_page(api: TestClient) -> None:
    sentence = api.post("/api/v1/artifacts", json={"title": "x", "status": "Nowhere"}).json()
    assert isinstance(sentence["detail"], str)
    shape = api.post("/api/v1/artifacts", json={}).json()["detail"]
    assert set(shape[0]) == {"type", "loc", "msg"} and shape[0]["loc"] == ["body", "title"]
    says(
        "api-errors",
        '{"detail": [{"type": "missing", "loc": ["body", "title"], "msg": "Field required"}]}',
        "the value you sent is not repeated",
    )
    assert api.get("/api/v1/artifacts", params={"limit": 0}).json()["detail"][0]["loc"] == [
        "query",
        "limit",
    ]
    for text in ("Artifact not found", "The artifact was never processed"):
        assert text in TEXTS["api-errors"], text
    assert (
        'HTTPException(503, "Too many open event streams")'
        in (ROOT / "openartifact" / "api" / "events.py").read_text()
    )
    says("api-errors", "too many open event streams")
    # a program reads the code, not the sentence
    queued = {"detail": "The artifact is already queued", "code": "queued"}
    assert (
        json.dumps(queued) in TEXTS["api-errors"].replace("`", "")
        or '"code": "queued"' in TEXTS["api-errors"]
    )
    for status in ("400", "401", "403", "404", "409", "413", "415", "422", "429", "502", "503"):
        assert re.search(rf"^\| {status} \|", TEXTS["api-errors"], re.MULTILINE), status


# ── the reference ────────────────────────────────────────────────────


def test_the_generated_reference_is_where_the_page_says(
    api: TestClient, migrated_settings: Settings
) -> None:
    spec = api.get("/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    v1 = {path for path in paths if path.startswith("/api/v1")}
    tags = {tag for path in v1 for op in paths[path].values() for tag in op["tags"]}
    assert tags == {"integration API"}
    for prefix in re.findall(r"`(/api/v1/[a-z\-]+)", TEXTS["api-reference"]):
        assert any(p.startswith(prefix) for p in v1), prefix
    for path in (
        "/api/v1/executions/{execution_id}/heartbeat",
        "/api/v1/pipelines/{ref}/observe",
        "/api/v1/notifications",
        "/api/v1/ui-layouts/{kind}/{name}",
        "/api/v1/guard-attachments",
        "/api/v1/artifacts/{ref}/archive",
    ):
        assert path in paths, path
    for path in re.findall(
        r"`(/api/v1/(?:artifacts|pipelines|lanes|executions)[^`]*?)`",
        TEXTS["api-cards"] + TEXTS["api-runs"],
    ):
        if "{" in path:
            assert re.sub(r"\{[^}]*\}", "{x}", path) in {
                re.sub(r"\{[^}]*\}", "{x}", p) for p in paths
            }, path
    assert api.get("/api/docs").status_code == 200
    says(
        "api-reference",
        "`/openapi.json`",
        "`/api/docs`",
        "cdn.jsdelivr.net",
        "**Authorize**",
        "**integration API**",
    )
    off = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": SECRET_KEY, "docs_enabled": False}
    )
    with TestClient(_create_app(off), headers=BEARER) as c:
        assert c.get("/api/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 200
    says("api-reference", "`OPENARTIFACT_DOCS_ENABLED=false`")
    # the assistant is not on the integration interface and refuses a bearer header
    assert not any("assistant" in p for p in v1)
    assert api.get("/api/assistant/sessions").json() == {
        "detail": "The assistant is only available from the application window."
    }


# ── the MCP server ───────────────────────────────────────────────────


def rpc(
    api: TestClient, method: str, params: dict[str, Any] | None = None, **headers: str
) -> dict[str, Any]:
    response = api.post(
        "/mcp",
        headers={**MCP_HEADERS, **headers},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            **({"params": params} if params else {}),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict)
    return body


def tool(api: TestClient, name: str, **arguments: Any) -> dict[str, Any]:
    return rpc(api, "tools/call", {"name": name, "arguments": arguments})["result"]  # type: ignore[no-any-return]


def test_the_tools_of_the_server_are_the_rows_of_the_tools_page(api: TestClient) -> None:
    tools = rpc(api, "tools/list")["result"]["tools"]
    names = [t["name"] for t in tools]
    rows = re.findall(
        r"^\| `([a-z_]+)` \| (yes|no) \| ([^|]*)\|", TEXTS["api-mcp-tools"], re.MULTILINE
    )
    assert [r[0] for r in rows] == sorted(
        {r[0] for r in rows}, key=[r[0] for r in rows].index
    )  # each once
    assert set(r[0] for r in rows) == set(names) and len(names) == len(rows) == 58
    says("api-mcp-tools", "The server offers **58 tools**")
    # the column Changes is the classification of the application
    board = {s.name: s.writes for s in BOARD_SPECS if "mcp" in s.surfaces}
    own_changes = {
        "set_stop_switch",
        "set_guard_enabled",
        "set_observe_mode",
        "release_observe_block",
        "observe_again",
        "heartbeat",
    }
    for name, changes, _ in rows:
        expected = board.get(name, name in own_changes)
        assert (changes == "yes") == expected, name
    assert {t.name for t in mcp_tools.OWN_TOOLS} == {n for n in names if n not in board}
    # the column Needs names the required arguments (or the either-or the page describes)
    for name, _, needs in rows:
        required = next(t for t in tools if t["name"] == name)["inputSchema"].get("required") or []
        named = re.findall(r"`([a-z_]+)`", needs)
        if name in ("rerun_execution", "acknowledge_executions"):
            assert required == []
        else:
            assert named == required, (name, named, required)
    # no tool deletes
    assert not [n for n in names if n.startswith(("delete", "remove"))]
    says("api-mcp", "**It deletes nothing.**")


def test_the_raw_calls_of_the_page_work_and_the_server_says_what_the_page_says(
    api: TestClient,
) -> None:
    listed = api.post(
        "/mcp", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    )
    assert listed.status_code == 200 and set(listed.json()["result"]["tools"][0]) >= {
        "name",
        "description",
        "inputSchema",
    }
    lines = [
        'curl -s -X POST $OA/mcp \\\n  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \\\n  -H "Accept: application/json, text/event-stream" \\\n  -d \'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}\'',
        'curl -s -X POST $OA/mcp \\\n  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \\\n  -H "Accept: application/json, text/event-stream" \\\n  -d \'{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "count_artifacts", "arguments": {}}}\'',
    ]
    for line in lines:
        assert line in TEXTS["api-mcp"], line
    counted = api.post(
        "/mcp",
        headers=MCP_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "count_artifacts", "arguments": {}},
        },
    ).json()["result"]
    assert (
        counted["structuredContent"] == {"total": 0, "lane": None, "archived": "exclude"}
        and '```json\n{"total": 0, "lane": null, "archived": "exclude"}\n```' in TEXTS["api-mcp"]
    )
    assert json.loads(counted["content"][0]["text"]) == counted["structuredContent"]
    hello = rpc(
        api,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    )["result"]
    assert "Nothing here deletes." in hello["instructions"]
    assert set(hello["capabilities"]) == {"prompts", "resources", "tools"}
    says("api-mcp", '"Nothing here deletes."', "no prompts and no resources")
    # a stateless server: no session header, every call alone
    assert "mcp-session-id" not in {k.lower() for k in listed.headers}
    # the token only in the header: a token in the address is not read
    anonymous = TestClient(api.app)
    assert (
        anonymous.post(
            f"/mcp?token={TOKEN}",
            headers={"Accept": MCP_HEADERS["Accept"]},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        ).status_code
        == 401
    )
    says("api-mcp", "a token in the address is not read")


def test_the_errors_of_the_server_are_the_texts_of_the_page(api: TestClient) -> None:
    unknown = tool(api, "nope")
    assert unknown["isError"] is True and unknown["content"][0]["text"] == "Unknown tool: nope"
    missing = tool(api, "get_artifact")
    assert missing["isError"] is True and missing["content"][0]["text"].startswith(
        "Error executing tool get_artifact: 1 validation error for get_artifactArguments"
    )
    assert "Field required" in missing["content"][0]["text"]
    absent = tool(api, "get_processing_results", artifact="9999")
    assert (
        absent["content"][0]["text"]
        == "Error executing tool get_processing_results: Artifact not found"
    )
    says(
        "api-mcp",
        "Unknown tool: NAME",
        "Error executing tool get_processing_results: Artifact not found",
        "Error executing tool get_artifact: 1 validation error for get_artifactArguments",
        "`Field required`",
    )
    says(
        "api-errors",
        "Error executing tool get_processing_results: Artifact not found",
        "Unknown tool: NAME",
    )


def test_the_authors_and_the_limits_of_the_server(api: TestClient) -> None:
    card = api.post("/api/v1/artifacts", json={"title": "Card"}).json()
    number = str(card["number"])
    assert (
        tool(api, "add_comment", artifact=number, text="Plain")["structuredContent"]["author"]
        == "mcp"
    )
    assert (
        tool(api, "add_comment", artifact=number, text="Named", author="Robot")[
            "structuredContent"
        ]["author"]
        == "Robot"
    )
    token = api.post(
        "/api/credentials/internal", json={"type": "mcp_access_token", "name": "agent"}
    ).json()["token"]
    managed = TestClient(api.app)
    answer = managed.post(
        "/mcp",
        headers={"Authorization": f"Bearer {token}", "Accept": MCP_HEADERS["Accept"]},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "add_comment",
                "arguments": {"artifact": number, "text": "By token", "author": "Robot"},
            },
        },
    )
    assert answer.json()["result"]["structuredContent"]["author"] == "agent"
    says("api-mcp", "without one the author is `mcp`")
    # at most 50 cards in a bulk call, 20 in get_artifacts
    too_many = tool(api, "move_artifacts", artifacts=[str(n) for n in range(1, 52)], lane="Done")
    assert too_many["content"][0]["text"].endswith("At most 50 cards in one call (got 51)")
    twenty_one = tool(api, "get_artifacts", artifacts=[number] * 21)
    assert twenty_one["content"][0]["text"].endswith("At most 20 cards in one call (got 21)")
    long_note = tool(api, "send_notification", type="info", text="x" * 10)
    assert long_note["isError"] is False
    says(
        "api-mcp",
        "at most 50 cards in one bulk call",
        "20 cards in one `get_artifacts`",
        "a list of at most 500 cards",
        "at most 200 characters",
    )
    # the run started through a tool is recorded as started by mcp
    flow = build_pipeline(api, stages=1, name="Flow")
    _publish(api, flow)
    other = api.post("/api/v1/artifacts", json={"title": "Run", "pipeline_id": flow["id"]}).json()
    started = tool(api, "start_processing", artifact=str(other["number"]))["structuredContent"]
    assert started["started_by"] == "mcp"
    wait_until(
        lambda: api.get(f"/api/v1/artifacts/{other['number']}/run").json(),
        lambda r: r["status"] == "done",
    )
    says("api-mcp", "started by `mcp`")
    # the stop switch is a tool of the server only, and refused unless it is offered
    refused = tool(api, "set_stop_switch", active=True)
    assert refused["isError"] is True and "stop_unavailable" in refused["content"][0]["text"]
    says("api-mcp-tools", "`stop_unavailable`")
    # secrets and providers: names, never values
    assert api.put("/api/v1/secrets/DEMO_KEY", json={"value": "never-shown-12345"}).status_code in (
        200,
        201,
    )
    names = tool(api, "list_secrets")
    assert "never-shown-12345" not in json.dumps(names) and "DEMO_KEY" in json.dumps(names)
    says("api-mcp", "`list_secrets` gives names and dates, never values")
