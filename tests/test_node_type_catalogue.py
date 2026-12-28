"""The node kinds as a cached catalogue and a small overlay: the catalogue is the same for everyone and holds nothing of the instance or the
person, the overlay holds what is theirs, and the two together are what ``GET /api/node-types`` answers (the browser merges them,
``static/js/editor/node-types.js``; the same merge is written here to prove the server's halves fit)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.api.node_type_catalogue import catalogue_file, public_entries, unavailable_kinds
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.executors import CODE_DISABLED_REASON
from openartifact.engine.limits import RunLimitsWrite
from openartifact.graph.node_types import NODE_TYPES

IMMUTABLE = "public, max-age=31536000, immutable"
#: What only an instance or a person has: none of it may be in the public file.
OVERLAY_FIELDS = {"unavailable", "layout", "layout_customised"}


def merged(catalogue: list[dict[str, Any]], overlay: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The merge of ``mergeNodeTypes`` (``node-types.js``)."""
    over = {entry["kind"]: entry for entry in overlay}
    out = []
    for description in copy.deepcopy(catalogue):
        own = over.get(description["kind"])
        if own is None:
            out.append(description)
            continue
        settings = description["settings"]
        if "settings" in own:
            by_key = {s["key"]: s for s in settings}
            settings = [{**by_key[p["key"]], "section": p["section"]} for p in own["settings"]]
        changed = own.get("setting_fields", {})
        settings = [{**s, **changed.get(s["key"], {})} for s in settings]
        rest = {
            k: v
            for k, v in own.items()
            if k not in ("kind", "settings", "fields", "setting_fields")
        }
        out.append({**description, **own.get("fields", {}), **rest, "settings": settings})
    return out


def catalogue_of(client: TestClient, language: str = "en") -> list[dict[str, Any]]:
    url = client.app._static_urls(f"catalogue/node-types.{language}.json")  # type: ignore[attr-defined]
    answer = client.get(url)
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == IMMUTABLE
    parsed: list[dict[str, Any]] = answer.json()
    return parsed


def parity(client: TestClient, language: str = "en") -> list[dict[str, Any]]:
    """The merged value is the answer of ``/api/node-types`` in the language; returns the overlay."""
    headers = {"accept-language": language}
    overlay = client.get("/api/node-types/overlay", headers=headers).json()
    direct = client.get("/api/node-types", headers=headers).json()
    assert merged(catalogue_of(client, language), overlay) == direct
    assert [k["kind"] for k in direct] == [k["kind"] for k in catalogue_of(client, language)]
    parsed: list[dict[str, Any]] = overlay
    return parsed


def everything_larger() -> dict[str, int]:
    """Every limit a person can set, at the most it takes."""
    return {
        name: next(m.le for m in field.metadata if hasattr(m, "le"))
        for name, field in RunLimitsWrite.model_fields.items()
    }


def arrange(client: TestClient, kind: str) -> None:
    window = f"/api/ui-layouts/nodes/{kind}"
    saved = copy.deepcopy(client.get(window).json()["shipped"])
    saved["sections"].reverse()
    assert client.put(window, json=saved).status_code == 200


def test_the_merge_of_the_catalogue_and_the_overlay_is_the_node_types_answer(
    client: TestClient,
) -> None:
    overlay = parity(client)
    # this instance already has a kind it cannot run, and with the limits at their defaults the catalogue is the whole of the rest
    assert any("unavailable" in e for e in overlay)
    assert not any("fields" in e or "setting_fields" in e for e in overlay)


def test_an_arranged_window_a_changed_size_and_a_switch_are_in_the_overlay_and_merge_to_the_answer(
    client: TestClient,
) -> None:
    arrange(client, "http")
    arrange(client, "code")
    assert client.put("/api/settings/run-limits", json=everything_larger()).status_code == 200
    overlay = parity(client)
    assert parity(client, "de") == overlay, "the overlay is the same in every language"
    http = next(e for e in overlay if e["kind"] == "http")
    assert http["layout"] == {"sections": ["behaviour", "definition"]}
    assert http["layout_customised"] is True
    assert {p["section"] for p in http["settings"]} == {"behaviour", "definition"}
    changed = [e for e in overlay if "setting_fields" in e or "fields" in e]
    assert any("max_length" in f for e in changed for f in e["setting_fields"].values()), (
        "a content text takes the length stored now"
    )
    assert any(
        "field_limits" in f for e in changed for f in e.get("setting_fields", {}).values()
    ), "the limits of an input list follow the limit of the content"
    client.delete("/api/ui-layouts/nodes/http")
    assert "layout" not in next(e for e in parity(client) if e["kind"] == "http")


def test_the_catalogue_and_the_overlay_follow_the_language_of_the_request(
    client: TestClient,
) -> None:
    parity(client, "de")
    german = {k["kind"]: k["label"] for k in catalogue_of(client, "de")}
    english = {k["kind"]: k["label"] for k in catalogue_of(client, "en")}
    assert german != english, "the file of a language holds the texts of that language"


def test_the_overlay_names_only_the_kinds_that_have_something_and_never_a_text(
    client: TestClient,
) -> None:
    overlay = client.get("/api/node-types/overlay").json()
    assert len(json.dumps(overlay)) < 5_000, "the overlay is small: it is read on every open"
    assert all(len(entry) > 1 for entry in overlay)
    assert {e["kind"] for e in overlay} <= set(NODE_TYPES)
    assert not any("label" in e or "help" in json.dumps(e) for e in overlay)


def test_the_overlay_is_gated_like_the_node_types(client: TestClient) -> None:
    assert client.get("/api/node-types/overlay").status_code == 200
    assert client.get("/api/node-types/overlay").headers["cache-control"] == "no-store"


# ── the public file ──


def serving(settings: Settings, **changes: Any) -> TestClient:
    return TestClient(_create_app(settings.model_copy(update=changes)))


@pytest.fixture
def started(migrated_settings: Settings) -> Generator[Callable[..., TestClient], None, None]:
    opened: list[TestClient] = []

    def start(**changes: Any) -> TestClient:
        one = serving(migrated_settings, **changes)
        one.__enter__()
        opened.append(one)
        return one

    yield start
    for one in reversed(opened):
        one.__exit__(None, None, None)


@pytest.mark.slow(reason="starts a second application on the same database")
def test_the_catalogue_is_the_same_bytes_whatever_the_database_and_the_instance_hold(
    client: TestClient, started: Callable[..., TestClient]
) -> None:
    plain = {
        language: catalogue_file(language) for language in ("en", "de")
    }  # made from the manifests alone, before the database holds anything
    # another database state (an arranged window, other sizes) and another instance (Execute Command and Code switched off); the app starts on it
    arrange(client, "http")
    client.put("/api/settings/run-limits", json={**everything_larger()})
    other = started(code_nodes_enabled=False, code_scripts_enabled=False)
    assert other.get("/api/node-types/overlay").json() != []
    assert (
        client.get("/api/node-types/overlay").json() != other.get("/api/node-types/overlay").json()
    )
    for language, body in plain.items():
        for one in (client, other):
            url = one.app._static_urls(f"catalogue/node-types.{language}.json")  # type: ignore[attr-defined]
            assert one.get(url).content == body
    entries = json.loads(plain["en"])
    assert not any(OVERLAY_FIELDS & set(entry) for entry in entries)


def test_a_catalogue_under_another_build_is_the_current_file_never_stored(
    client: TestClient,
) -> None:
    current = client.get(
        client.app._static_urls("catalogue/node-types.en.json")  # type: ignore[attr-defined]
    )
    assert current.headers["cache-control"] == IMMUTABLE
    old = client.get("/static/v000000000000/catalogue/node-types.en.json")
    assert old.status_code == 200 and old.content == current.content
    assert old.headers["cache-control"] == "no-store"
    assert client.get("/static/v000000000000/catalogue/node-types.xx.json").status_code == 404


def test_the_switch_of_execute_command_covers_the_node_and_the_tool_of_an_agent() -> None:
    found = unavailable_kinds(Settings(code_nodes_enabled=False))
    assert {k for k, reason in found.items() if reason == CODE_DISABLED_REASON} == {
        "code",
        "code_tool",
    }


def test_the_catalogue_keeps_the_order_of_the_choices_as_the_api_answers_them() -> None:
    # the order of the value types is the order of the list the page offers, and a new condition takes the first one
    entries = json.loads(catalogue_file("en"))
    conditions = [e for e in entries if "value_types" in json.dumps(e)]
    assert conditions
    for entry, expected in zip(entries, public_entries("en"), strict=True):
        assert json.dumps(entry) == json.dumps(expected)
