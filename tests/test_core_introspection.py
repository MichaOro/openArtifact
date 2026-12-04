"""How the owner looks into the core (ADR-131): ``openartifact registry``, ``GET /api/system/registry`` and the line at the start."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import cli
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact_core import CORE_API_VERSION, Distribution, DistributionContext

URL = "/api/system/registry"
TOKEN = "t" * 40


def broken(ctx: DistributionContext) -> None:
    raise RuntimeError("nothing works here")


@pytest.fixture
def with_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two more distributions are announced: one that fails in its hook, one that needs a distribution that is not there."""
    found = [
        Distribution("broken", "0.2", broken),
        Distribution("lonely", "0.3", lambda ctx: None, needs=("absent",)),
    ]
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)


def slot(tree: dict[str, Any], name: str) -> dict[str, Any]:
    (found,) = [s for s in tree["slots"] if s["name"] == name]
    return found  # type: ignore[no-any-return]


# ── the command ──────────────────────────────────────────────────────


def test_the_command_prints_slots_contributions_distributions_and_refusals(
    capsys: pytest.CaptureFixture[str], with_extra: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["openartifact", "registry"])
    with pytest.raises(SystemExit) as stop:
        cli.main()
    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert f"core api {CORE_API_VERSION}" in out
    assert "openartifact.nav  [additive, owner openartifact]" in out
    assert "shell.region.navigation  [additive, owner core]" in out
    assert "openartifact.artifact-dialog.rail.actions  [additive, owner openartifact]" in out
    assert "openartifact.nav/board  [additive, owner openartifact]" in out
    assert "0. assistant  order 100 (number)  from openartifact  (ShellComponent)" in out
    assert "  openartifact " in out.split("slots")[0]
    assert "broken 0.2: its register hook failed (RuntimeError: nothing works here)" in out
    assert "lonely 0.3: it needs absent, which is not installed" in out


def test_the_command_can_print_json_and_refuses_what_it_does_not_know(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.registry_command(["--json"]) == 0
    tree = json.loads(capsys.readouterr().out)
    assert [d["name"] for d in tree["distributions"]] == ["openartifact"]
    assert slot(tree, "shell.region.panels")["contributions"][0]["key"] == "assistant"
    assert cli.registry_command(["--wrong"]) == 2
    assert "usage: openartifact registry" in capsys.readouterr().err


# ── the endpoint ─────────────────────────────────────────────────────


def test_the_endpoint_returns_the_tree_of_the_command(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = client.get(URL)
    assert response.status_code == 200, response.text
    tree = response.json()
    cli.registry_command(["--json"])
    assert tree == json.loads(capsys.readouterr().out)
    nav = slot(tree, "openartifact.nav")
    assert nav["owner"] == "openartifact"
    assert [c["key"] for c in nav["contributions"]][:4] == [
        "board",
        "pipeline",
        "executions",
        "settings",
    ]
    assert [c["source"] for c in nav["contributions"]][:2] == ["number", "number"]
    assert [c["key"] for c in slot(tree, "openartifact.nav/pipeline")["contributions"]] == [
        "actions",
        "guards",
        "agents",
    ]
    assert {c["distribution"] for c in nav["contributions"]} == {"openartifact"}
    assert tree["distributions"] == [
        {"name": "openartifact", "version": tree["distributions"][0]["version"], "needs": []}
    ]
    rail = slot(tree, "openartifact.artifact-dialog.rail.fields")
    assert rail["owner"] == "openartifact"
    assert tree["refused"] == []


def test_the_endpoint_names_the_refused_distributions(
    migrated_settings: Settings, with_extra: None
) -> None:
    with TestClient(_create_app(migrated_settings)) as client:
        tree = client.get(URL).json()
    assert {r["name"] for r in tree["refused"]} == {"broken", "lonely"}
    assert [d["name"] for d in tree["distributions"]] == ["openartifact"]
    assert "broken" not in {  # nothing of a refused distribution is left in a slot
        c["distribution"] for s in tree["slots"] for c in s["contributions"]
    }


def test_the_endpoint_wants_the_token_when_one_is_set(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "allowed_hosts": "testserver"}
    )
    with TestClient(_create_app(settings)) as client:
        assert client.get(URL).status_code == 401
        assert client.get(URL, headers={"Authorization": "Bearer wrong"}).status_code == 401
        allowed = client.get(URL, headers={"Authorization": f"Bearer {TOKEN}"})
        assert allowed.status_code == 200
        assert client.post(URL, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 405
        assert (
            client.get(
                "/api/v1/system/registry", headers={"Authorization": f"Bearer {TOKEN}"}
            ).status_code
            == 404
        )


# ── the line at the start ────────────────────────────────────────────


def test_the_start_says_in_one_line_what_was_loaded(
    migrated_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO), TestClient(_create_app(migrated_settings)):
        pass
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Registry: ")]
    assert len(lines) == 1
    assert f"core api {CORE_API_VERSION}; distributions: openartifact " in lines[0]
    assert "openartifact.nav(6)" in lines[0]
    assert "shell.region.panels(1)" in lines[0]
    assert "openartifact.artifact-dialog.rail.fields(9)" in lines[0]
    assert "below contributions" in lines[0]
    assert "refused" not in lines[0]
