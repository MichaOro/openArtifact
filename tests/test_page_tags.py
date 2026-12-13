"""The tags of the management pages (card #633, ADR-176): a pool per page (agents, guards, pipelines, actions), tags an element carries only
from the pool of its page, rename and delete with their effects, and the lists filtered (every tag given, the status, a text) and ordered
on the server, the same on ``/api``, ``/api/v1``, MCP and the assistant's list tools."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.page_tags import service as page_tags_service
from openartifact.page_tags.schemas import MAX_PAGE_TAGS
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_provider
from tests.helpers import graph_url, node, page_tags, post

MCP_HEADERS = {**HEADERS, "Accept": "application/json, text/event-stream"}
GUARD = {
    "trigger": {"type": "event", "events": ["enter"]},
    "when": {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
    },
    "consequence": "continue",
}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A client with the API token: it reaches ``/api``, ``/api/v1`` and ``/mcp``."""
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


def _agent(api: TestClient, name: str, *tags: str, publish: bool = False) -> dict[str, Any]:
    made = post(
        api, "/api/agents", name=name, draft={"user_prompt": f"Say {name}"}, tags=list(tags)
    )
    if publish:
        response = api.post(f"/api/agents/{made['id']}/publish")
        assert response.status_code == 200, response.text
        made = response.json()["agent"]
    return made


def _guard(api: TestClient, name: str, *tags: str) -> dict[str, Any]:
    return post(api, "/api/guards", name=name, tags=list(tags), **GUARD)


def _names(api: TestClient, url: str, **params: Any) -> list[str]:
    response = api.get(url, params=params)
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()]


def _pool(api: TestClient, page: str) -> dict[str, dict[str, Any]]:
    return {t["name"]: t for t in api.get(f"/api/tags/{page}").json()["tags"]}


# ── the pools ────────────────────────────────────────────────────────


def test_each_page_has_its_own_pool_and_the_same_name_on_two_pages_is_two_tags(
    api: TestClient,
) -> None:
    agents = page_tags(api, "agents", "Agentic", "OpenAI")
    guards = page_tags(api, "guards", "Agentic")
    assert [t["name"] for t in agents] == ["Agentic", "OpenAI"], "by name"
    assert [t["name"] for t in guards] == ["Agentic"], "a page lists only its own tags"
    assert agents[0]["id"] != guards[0]["id"], "the same name on another page is another tag"
    assert api.get("/api/tags/pipelines").json() == {
        "page": "pipelines",
        "tags": [],
        "max_tags": 500,
    }
    refused = api.get("/api/tags/cards")
    assert refused.status_code == 422, "only the four management pages have a pool"


def test_a_tag_name_is_tidied_unique_on_its_page_ignoring_case_and_has_its_limits(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = page_tags(api, "agents", "  Open   AI  ")
    assert [t["name"] for t in made] == ["Open AI"], "trimmed, inner spaces made one"
    taken = api.post("/api/tags/agents", json={"name": "open ai"})
    assert taken.status_code == 409 and "has a tag 'Open AI' already" in taken.json()["detail"]
    assert api.post("/api/tags/agents", json={"name": "x" * 33}).status_code == 422
    assert api.post("/api/tags/agents", json={"name": "x" * 32}).status_code == 201
    control = api.post("/api/tags/agents", json={"name": "bad\x07name"})
    assert control.status_code == 422 and "control characters" in control.json()["detail"]
    empty = api.post("/api/tags/agents", json={"name": "   "})
    assert empty.status_code == 422 and empty.json()["detail"] == "A tag needs a name"
    assert MAX_PAGE_TAGS == 500, "the owner's limit per page"
    monkeypatch.setattr(page_tags_service, "MAX_PAGE_TAGS", 3)
    page_tags(api, "agents", "third")
    full = api.post("/api/tags/agents", json={"name": "fourth"})
    assert full.status_code == 422 and full.json()["detail"] == "A page holds at most 3 tags"
    assert api.post("/api/tags/guards", json={"name": "fourth"}).status_code == 201, (
        "the limit counts per page"
    )


# ── what an element carries ──────────────────────────────────────────


def test_an_element_carries_only_tags_of_its_own_page_and_an_unknown_one_is_a_clear_422(
    api: TestClient,
) -> None:
    page_tags(api, "agents", "Anthropic")
    page_tags(api, "guards", "Budget")
    page_tags(api, "actions", "Review")
    wrong_page = api.post(
        "/api/agents", json={"name": "A", "tags": ["Budget"], "draft": {"user_prompt": "x"}}
    )
    assert wrong_page.status_code == 422
    assert wrong_page.json() == {
        "detail": "The agents page has no tag 'Budget': a tag is chosen from the page's tags, make it there first",
        "code": "unknown_tag",
    }
    assert api.get("/api/agents").json() == [], "nothing was made"
    pipeline = api.post("/api/pipelines", json={"name": "P", "tags": ["Review"]})
    assert (
        pipeline.status_code == 422
        and "The pipelines page has no tag 'Review'" in (pipeline.json()["detail"])
    )
    guard = api.post("/api/guards", json={"name": "G", "tags": ["Budget", "x", "y"], **GUARD})
    assert guard.status_code == 422 and "has no tags 'x', 'y'" in guard.json()["detail"]
    too_many = api.post("/api/actions", json={"name": "A", "tags": [f"t{n}" for n in range(21)]})
    assert too_many.status_code == 422 and "at most 20 tags" in json.dumps(too_many.json())


def test_each_of_the_four_elements_carries_tags_set_when_made_and_when_changed(
    api: TestClient,
) -> None:
    page_tags(api, "agents", "Anthropic", "GitHub")
    page_tags(api, "guards", "Budget", "Loops")
    page_tags(api, "pipelines", "Release")
    page_tags(api, "actions", "Review", "Mail")
    agent = _agent(api, "Coder", "github", "ANTHROPIC")
    assert agent["tags"] == ["GitHub", "Anthropic"], "the order given, the pool's spelling"
    replaced = api.patch(f"/api/agents/{agent['id']}", json={"tags": ["GitHub"]})
    assert replaced.status_code == 200 and replaced.json()["tags"] == ["GitHub"], "all its tags"
    kept = api.patch(f"/api/agents/{agent['id']}", json={"description": "Writes code"}).json()
    assert kept["tags"] == ["GitHub"], "left out: unchanged"
    assert api.get(f"/api/agents/{agent['id']}").json()["tags"] == ["GitHub"]
    assert api.get("/api/agents").json()[0]["tags"] == ["GitHub"]

    guard = _guard(api, "Cap", "Budget")
    assert guard["tags"] == ["Budget"]
    changed = api.patch(f"/api/guards/{guard['id']}", json={"tags": ["Loops", "Budget"]}).json()
    assert changed["tags"] == ["Loops", "Budget"]
    assert changed["draft_changed"] is False and changed["published_version"] is None
    assert api.get(f"/api/guards/{guard['id']}").json()["tags"] == ["Loops", "Budget"]
    cleared = api.patch(f"/api/guards/{guard['id']}", json={"tags": []}).json()
    assert cleared["tags"] == [], "[] takes every tag off"

    flow = post(api, "/api/pipelines", name="Ship", tags=["release"])
    assert flow["tags"] == ["Release"]
    action = post(api, "/api/actions", name="Judge", tags=["Review"])
    moved = api.patch(graph_url(action), json={"tags": ["mail", "review"]}).json()
    assert moved["tags"] == ["Mail", "Review"]
    assert api.get(graph_url(action)).json()["graph"]["tags"] == ["Mail", "Review"]
    assert {t["name"]: t["used_by"] for t in api.get("/api/tags/actions").json()["tags"]} == {
        "Mail": 1,
        "Review": 1,
    }


def test_a_change_of_its_tags_is_a_change_of_the_agent_or_guard(api: TestClient) -> None:
    page_tags(api, "agents", "Anthropic")
    page_tags(api, "guards", "Budget")
    agent = _agent(api, "Coder")
    tagged = api.patch(f"/api/agents/{agent['id']}", json={"tags": ["Anthropic"]}).json()
    assert tagged["updated_at"] > agent["updated_at"], "the date of the change moves"
    same = api.patch(f"/api/agents/{agent['id']}", json={"tags": ["anthropic"]}).json()
    assert same["updated_at"] == tagged["updated_at"], "the same tags again change nothing"
    entries = api.get(f"/api/agents/{agent['id']}/changes").json()["items"]
    assert [(e["kind"], e["data"]) for e in entries[:1]] == [
        ("settings_changed", {"fields": ["tags"]})
    ]
    guard = _guard(api, "Cap")
    retagged = api.patch(f"/api/guards/{guard['id']}", json={"tags": ["Budget"]}).json()
    assert retagged["updated_at"] > guard["updated_at"]
    entries = api.get(f"/api/guards/{guard['id']}/changes").json()["items"]
    assert (entries[0]["kind"], entries[0]["data"]) == ("settings_changed", {"fields": ["tags"]})


def test_the_pool_counts_its_uses_and_a_deleted_element_takes_its_links_along(
    api: TestClient,
) -> None:
    page_tags(api, "agents", "Anthropic", "Spare")
    first = _agent(api, "One", "Anthropic")
    _agent(api, "Two", "Anthropic")
    assert {n: t["used_by"] for n, t in _pool(api, "agents").items()} == {
        "Anthropic": 2,
        "Spare": 0,
    }
    assert api.delete(f"/api/agents/{first['id']}").status_code == 204
    assert _pool(api, "agents")["Anthropic"]["used_by"] == 1


# ── rename and delete ────────────────────────────────────────────────


def test_a_rename_is_seen_on_every_element_and_moves_no_date_of_change(api: TestClient) -> None:
    page_tags(api, "agents", "Antropic", "OpenAI")
    page_tags(api, "pipelines", "relase")
    agent = _agent(api, "Coder", "Antropic")
    flow = post(api, "/api/pipelines", name="Ship", tags=["relase"])
    before = api.get(graph_url(flow)).json()["graph"]

    renamed = api.patch("/api/tags/agents/Antropic", json={"name": "Anthropic"})
    assert renamed.status_code == 200
    assert [t["name"] for t in renamed.json()["tags"]] == ["Anthropic", "OpenAI"]
    after_agent = api.get(f"/api/agents/{agent['id']}").json()
    assert after_agent["tags"] == ["Anthropic"]
    assert after_agent["updated_at"] == agent["updated_at"], (
        "a change of the pool is no change of it"
    )

    pipeline_tag = _pool(api, "pipelines")["relase"]
    assert (
        api.patch(f"/api/tags/pipelines/{pipeline_tag['id']}", json={"name": "Release"}).status_code
        == 200
    )
    after = api.get(graph_url(flow)).json()["graph"]
    assert after["tags"] == ["Release"], "the list the graph API reads follows"
    assert after["updated_at"] == before["updated_at"]
    assert _names(api, "/api/pipelines", tag="release") == ["Ship"]

    clash = api.patch("/api/tags/agents/Anthropic", json={"name": "openai"})
    assert clash.status_code == 409 and "has a tag 'OpenAI' already" in clash.json()["detail"]
    case = api.patch("/api/tags/agents/Anthropic", json={"name": "ANTHROPIC"})
    assert case.status_code == 200, "another case of its own name is allowed"
    missing = api.patch("/api/tags/agents/Nope", json={"name": "Other"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "There is no tag 'Nope' on the agents page"


def test_deleting_a_used_tag_asks_first_and_says_how_many_elements_lose_it(
    api: TestClient,
) -> None:
    page_tags(api, "actions", "Mail", "Spare")
    one = post(api, "/api/actions", name="One", tags=["Mail"])
    post(api, "/api/actions", name="Two", tags=["Mail", "Spare"])
    before = api.get(graph_url(one)).json()["graph"]

    asked = api.delete("/api/tags/actions/mail")
    assert asked.status_code == 409
    assert asked.json() == {
        "detail": "The tag 'Mail' is on 2 actions: send confirm=true to take it off them and delete it",
        "code": "tag_in_use",
        "used_by": 2,
    }
    assert "Mail" in _pool(api, "actions"), "nothing was deleted"

    done = api.delete("/api/tags/actions/mail", params={"confirm": "true"})
    assert done.status_code == 200
    assert done.json()["removed_from"] == 2
    assert [t["name"] for t in done.json()["tags"]] == ["Spare"]
    assert {a["name"]: a["tags"] for a in api.get("/api/actions").json()} == {
        "One": [],
        "Two": ["Spare"],
    }
    after = api.get(graph_url(one)).json()["graph"]
    assert after["updated_at"] == before["updated_at"]

    page_tags(api, "actions", "Unused")
    unused = api.delete("/api/tags/actions/Unused")
    assert unused.status_code == 200 and unused.json()["removed_from"] == 0, "no question needed"


# ── the lists: filter and order ──────────────────────────────────────


def test_the_tag_filter_keeps_only_elements_that_carry_every_tag_given(api: TestClient) -> None:
    page_tags(api, "agents", "Anthropic", "GitHub", "Jira")
    _agent(api, "Both", "Anthropic", "GitHub")
    _agent(api, "Only Anthropic", "Anthropic")
    _agent(api, "None")
    assert _names(api, "/api/agents", tag="anthropic") == ["Both", "Only Anthropic"]
    assert _names(api, "/api/agents", tag=["Anthropic", "GitHub"]) == ["Both"], "AND, not OR"
    assert _names(api, "/api/agents", tag=["Anthropic", "Jira"]) == []
    assert _names(api, "/api/agents", tag="Nothing") == [], "a tag the page has not keeps nothing"

    page_tags(api, "guards", "Budget", "Loops")
    _guard(api, "Cap", "Budget", "Loops")
    _guard(api, "Watch", "Loops")
    assert _names(api, "/api/guards", tag=["loops", "budget"]) == ["Cap"]

    page_tags(api, "pipelines", "Release", "Nightly")
    post(api, "/api/pipelines", name="Ship", tags=["Release", "Nightly"])
    post(api, "/api/pipelines", name="Build", tags=["Nightly"])
    assert _names(api, "/api/pipelines", tag=["Nightly", "Release"]) == ["Ship"]
    assert sorted(_names(api, "/api/pipelines", tag="nightly")) == ["Build", "Ship"], (
        "one tag as before"
    )

    too_many = api.get("/api/agents", params={"tag": [f"t{n}" for n in range(21)]})
    assert too_many.status_code == 422 and too_many.json()["detail"] == "Filter by at most 20 tags"
    too_long = api.get("/api/actions", params={"tag": "x" * 33})
    assert too_long.status_code == 422


def test_the_status_filter_of_agents_published_never_published_and_changed(
    api: TestClient,
) -> None:
    _agent(api, "Draft only")
    _agent(api, "Live", publish=True)
    changed = _agent(api, "Edited", publish=True)
    edited = api.put(f"/api/agents/{changed['id']}/draft", json={"user_prompt": "Say more"})
    assert edited.status_code == 200 and edited.json()["draft_changed"] is True
    assert _names(api, "/api/agents", status="published") == ["Live"]
    assert _names(api, "/api/agents", status="unpublished") == ["Draft only", "Edited"]
    assert api.get("/api/agents", params={"status": "draft"}).status_code == 422


def test_the_status_filter_of_guards_published_never_published_and_changed(
    api: TestClient,
) -> None:
    _guard(api, "Draft only")
    live = _guard(api, "Live")
    edited = _guard(api, "Edited")
    for guard in (live, edited):
        assert api.post(f"/api/guards/{guard['id']}/publish").status_code == 200
    changed = api.patch(f"/api/guards/{edited['id']}", json={"description": "now stricter"}).json()
    assert changed["draft_changed"] is True
    assert _names(api, "/api/guards", status="published") == ["Live"]
    assert _names(api, "/api/guards", status="unpublished") == ["Draft only", "Edited"], (
        "a guard never published is unpublished, though its draft_changed is false"
    )


def test_the_status_filter_of_pipelines_and_actions(api: TestClient) -> None:
    for kind in ("pipelines", "actions"):
        post(api, f"/api/{kind}", name="Draft only")
        live = post(api, f"/api/{kind}", name="Live")
        edited = post(api, f"/api/{kind}", name="Edited")
        for graph in (live, edited):
            assert api.post(f"{graph_url(graph)}/publish").status_code == 200
        start = api.get(graph_url(edited)).json()["nodes"][0]
        renamed = api.patch(f"{graph_url(edited)}/nodes/{start['id']}", json={"name": "Begin"})
        assert renamed.status_code == 200, renamed.text
        assert api.get(graph_url(edited)).json()["graph"]["draft_changed"] is True
        assert _names(api, f"/api/{kind}", status="published") == ["Live"], kind
        assert sorted(_names(api, f"/api/{kind}", status="unpublished")) == ["Draft only", "Edited"]


def test_the_lists_order_by_name_creation_and_change_and_keep_their_old_order_without_sort(
    api: TestClient,
) -> None:
    first = _agent(api, "beta")
    _agent(api, "Alpha")
    _agent(api, "gamma")
    api.patch(f"/api/agents/{first['id']}", json={"description": "touched last"})
    assert _names(api, "/api/agents") == ["Alpha", "beta", "gamma"], "by name, as before"
    assert _names(api, "/api/agents", sort="name") == ["Alpha", "beta", "gamma"], "ignoring case"
    assert _names(api, "/api/agents", sort="name_desc") == ["gamma", "beta", "Alpha"]
    assert _names(api, "/api/agents", sort="created") == ["gamma", "Alpha", "beta"]
    assert _names(api, "/api/agents", sort="created_asc") == ["beta", "Alpha", "gamma"]
    assert _names(api, "/api/agents", sort="changed") == ["beta", "gamma", "Alpha"]
    assert _names(api, "/api/agents", sort="changed_asc") == ["Alpha", "gamma", "beta"]
    assert api.get("/api/agents", params={"sort": "used"}).status_code == 422, (
        "agents have no use order"
    )

    used = _guard(api, "Used")
    _guard(api, "Aside")
    flow = post(api, "/api/pipelines", name="Flow")
    attached = api.post(
        "/api/guard-attachments",
        json={"guard_id": used["id"], "graph_id": flow["id"], "scope_type": "pipeline"},
    )
    assert attached.status_code == 201, attached.text
    assert _names(api, "/api/guards") == ["Aside", "Used"]
    assert _names(api, "/api/guards", sort="used") == ["Used", "Aside"], "attached the most first"

    post(api, "/api/pipelines", name="Big")
    big = next(p for p in api.get("/api/pipelines").json() if p["name"] == "Big")
    node(api, big, "stage", name="Stage")
    assert _names(api, "/api/pipelines") == ["Big", "Flow"], "the last changed first, as before"
    assert _names(api, "/api/pipelines", sort="nodes")[0] == "Big"
    assert _names(api, "/api/pipelines", sort="changed_asc") == ["Flow", "Big"]


def test_text_status_and_tags_combine_and_the_text_reads_name_description_and_tags(
    api: TestClient,
) -> None:
    page_tags(api, "agents", "Jira")
    _agent(api, "Ticket bot", "Jira", publish=True)
    _agent(api, "Helper", "Jira")
    writer = _agent(api, "Writer")
    api.patch(f"/api/agents/{writer['id']}", json={"description": "answers JIRA mails"})
    assert _names(api, "/api/agents", q="jira") == ["Helper", "Ticket bot", "Writer"]
    assert _names(api, "/api/agents", q="jira", tag="Jira", status="unpublished") == ["Helper"]
    page_tags(api, "guards", "Budget")
    _guard(api, "Cap", "Budget")
    _guard(api, "Other")
    assert _names(api, "/api/guards", q="budg") == ["Cap"]


# ── the search finds what each page found in the browser before (ADR-176 addendum 3) ──


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


def test_the_search_finds_an_agent_by_the_start_of_its_prompt_its_provider_and_its_model(
    api: TestClient, llm: FakeLlm
) -> None:
    """The agents page searched the start of the prompt, the model and "provider · model" of a card in the browser."""
    provider = make_provider(api, llm, name="liteLLM")
    post(
        api,
        "/api/agents",
        name="Summariser",
        draft={
            "user_prompt": "Summarise the ticket",
            "provider_id": provider["id"],
            "model": "small",
        },
    )
    _agent(api, "Plain")
    for prefix in ("/api", "/api/v1"):
        assert _names(api, f"{prefix}/agents", q="summarise THE") == [
            "Summariser"
        ]  # the start of the prompt
        assert _names(api, f"{prefix}/agents", q="small") == ["Summariser"]  # the model
        assert _names(api, f"{prefix}/agents", q="litellm") == [
            "Summariser"
        ]  # the provider by its name
        assert _names(api, f"{prefix}/agents", q="liteLLM · small") == [
            "Summariser"
        ]  # as a card shows both
    assert _names(api, "/api/agents", q="say plain") == ["Plain"]
    assert _names(api, "/api/agents", q="nowhere") == []


def test_the_search_finds_a_guard_by_its_trigger_and_its_condition_in_the_language_of_the_request(
    api: TestClient,
) -> None:
    """The guards page searched the line it shows of a guard: what fires it and its condition in words, as the user reads them."""
    lane = api.get("/api/lanes").json()[0]
    when = {
        "type": "group",
        "mode": "all",
        "items": [
            {"type": "condition", "field": "idle", "op": "at_least", "value": 900},
            {"type": "condition", "field": f"lane.{lane['id']}", "op": "at_least", "value": 3},
        ],
    }
    post(
        api,
        "/api/guards",
        name="Stall",
        trigger={"type": "interval", "every_seconds": 60},
        when=when,
        consequence="pause",
    )
    _guard(api, "Rounds")  # on entered, rounds of the scope at least 1
    assert _names(api, "/api/guards", q="every 1 minute") == ["Stall"]
    assert _names(api, "/api/guards", q="time without progress is at least 15 minutes") == ["Stall"]
    assert _names(api, "/api/guards", q=f"artifacts in lane {lane['title']} is at least 3") == [
        "Stall"
    ]
    assert _names(api, "/api/guards", q="On entered") == ["Rounds"]
    assert _names(api, "/api/guards", q="rounds of the scope is at least 1") == ["Rounds"]
    assert _names(api, "/api/v1/guards", q="every 1 minute") == ["Stall"]
    german = {"Accept-Language": "de"}
    found = api.get(
        "/api/guards",
        params={"q": "zeit ohne fortschritt ist mindestens 15 minuten"},
        headers=german,
    )
    assert [g["name"] for g in found.json()] == ["Stall"], "the words of the page in its language"
    found = api.get("/api/guards", params={"q": "Bei Betreten"}, headers=german)
    assert [g["name"] for g in found.json()] == ["Rounds"]


def test_the_search_of_pipelines_and_actions_reads_the_name_the_description_and_the_tags(
    api: TestClient,
) -> None:
    """What the pipelines and actions page searched in the browser: the name, the description and the tags."""
    for page in ("pipelines", "actions"):
        page_tags(api, page, "Jira")
        post(api, f"/api/{page}", name="Ticket flow", description="Answers MAIL", tags=["Jira"])
        post(api, f"/api/{page}", name="Other")
        assert _names(api, f"/api/{page}", q="ticket") == ["Ticket flow"]
        assert _names(api, f"/api/{page}", q="answers mail") == ["Ticket flow"]
        assert _names(api, f"/api/{page}", q="jir") == ["Ticket flow"]


# ── the other ways in ────────────────────────────────────────────────


def _mcp_tool(api: TestClient, name: str, **arguments: Any) -> tuple[bool, Any]:
    response = api.post(
        "/mcp",
        headers=MCP_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    text = result["content"][0]["text"] if result["content"] else "[]"
    if result.get("isError"):
        return True, text
    return False, result.get("structuredContent", {}).get("result", json.loads(text))


def test_the_integration_api_and_mcp_have_the_pools_and_the_same_filters(api: TestClient) -> None:
    made = api.post("/api/v1/tags/agents", json={"name": "Anthropic"})
    assert made.status_code == 201 and made.json()["tags"][0]["name"] == "Anthropic"
    agent = api.post(
        "/api/v1/agents",
        json={"name": "Coder", "draft": {"user_prompt": "x"}, "tags": ["Anthropic"]},
    ).json()
    assert agent["tags"] == ["Anthropic"]
    _agent(api, "Plain", publish=True)
    assert _names(api, "/api/v1/agents", tag="anthropic") == ["Coder"]
    assert _names(api, "/api/v1/agents", status="published", sort="name_desc") == ["Plain"]
    page_tags(api, "guards", "Budget")
    _guard(api, "Cap", "Budget")
    _guard(api, "Other")
    assert _names(api, "/api/v1/guards", tag="Budget") == ["Cap"]
    assert api.get("/api/v1/tags/guards").json()["tags"][0]["used_by"] == 1
    refused = api.patch(f"/api/v1/agents/{agent['id']}", json={"tags": ["Budget"]})
    assert refused.status_code == 422 and refused.json()["code"] == "unknown_tag"

    error, listed = _mcp_tool(api, "list_agents", tags=["Anthropic"])
    assert not error and [(a["name"], a["tags"]) for a in listed] == [("Coder", ["Anthropic"])]
    error, listed = _mcp_tool(api, "list_agents", status="published")
    assert not error and [a["name"] for a in listed] == ["Plain"]
    error, listed = _mcp_tool(api, "list_guards", tags=["budget"], sort="name_desc")
    assert not error and [g["name"] for g in listed] == ["Cap"]
    error, text = _mcp_tool(api, "list_agents", sort="used")
    assert error and "Unknown order 'used'" in text
