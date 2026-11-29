"""Secrets only through the credential store (ADR-102): the inventory of the settings of every node kind.

Two rules are enforced for every manifest of ``openartifact/graph/nodes/*.yaml`` (the tools included), so a new node cannot bring a place
where a secret is typed in:

* a setting whose key or label says secret, token, password, api key, key or credential is a credential field (``type: credential``) or takes
  only the NAME of a stored secret (``secret_name`` / ``secret_names``) or a value of the run (``not_secret``); the few that are only numbers
  or words (``max_tokens``) are named here;
* every setting that takes text refuses a text with the shape of a known token when it is saved (``Setting.validate``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from openartifact.graph.node_types import NODE_TYPES, SettingError
from openartifact.graph.validators import VALIDATORS
from openartifact.models import NodeKind

NODES = Path(__file__).resolve().parents[1] / "openartifact" / "graph" / "nodes"
SUSPECT = re.compile(r"secret|token|password|passwd|api[_-]?key|\bkey\b|credential", re.IGNORECASE)
#: Settings that only look like a secret by their name: numbers of the model's tokens
LEGITIMATE = {("agent", "max_tokens"), ("agent", "token_budget")}
#: What makes a setting safe: it holds the NAME of a stored secret, or a value of the run that can never be a secret
SAFE_CHECKS = {"secret_name", "secret_names", "not_secret"}
GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def _all_settings() -> list[tuple[str, Any]]:
    """Every setting of every node kind as the application loads it (the manifests with their shared parts resolved)."""
    return [(kind, s) for kind, node_type in NODE_TYPES.items() for s in node_type.settings]


def test_the_manifests_were_found() -> None:
    kinds = {kind for kind, _ in _all_settings()}
    assert {"http", "code", "github", "postgres", "mcp_tool", "agent"} <= kinds
    assert len(list(NODES.glob("*.yaml"))) >= 20  # the files this test is about


@pytest.mark.parametrize(
    ("kind", "setting"),
    [
        (kind, setting)
        for kind, setting in _all_settings()
        if SUSPECT.search(f"{setting.key} {setting.label}")
    ],
    ids=lambda value: value if isinstance(value, str) else value.key,
)
def test_a_setting_that_sounds_like_a_secret_is_a_credential_field_or_holds_only_a_name(
    kind: str, setting: Any
) -> None:
    if (kind, setting.key) in LEGITIMATE:
        pytest.skip("a number of the model's tokens, not a secret")
    safe = setting.type == "credential" or any(
        setting.check is VALIDATORS[name] for name in SAFE_CHECKS
    )
    assert safe, (
        f"{kind}.{setting.key} ({setting.label}) takes free text but sounds like a secret: make it a "
        "`type: credential` field, or give it the check `secret_name`; a secret is never typed into a node (ADR-102)"
    )


def _text_settings() -> list[tuple[str, Any]]:
    text_types = {"text", "lines", "code", "credential"}
    return [
        (kind, s)
        for kind, node_type in NODE_TYPES.items()
        for s in node_type.settings
        if s.type in text_types
    ]


def test_there_are_text_settings_to_look_at() -> None:
    assert len(_text_settings()) > 20
    assert {s.type for _, s in _text_settings()} >= {"text", "lines"}


@pytest.mark.parametrize(
    ("kind", "setting"),
    _text_settings(),
    ids=lambda value: value if isinstance(value, str) else value.key,
)
def test_every_text_setting_refuses_a_token_shape_and_never_repeats_it(
    kind: str, setting: Any
) -> None:
    with pytest.raises(SettingError) as refused:
        setting.validate(f"before {GITHUB} after")
    assert GITHUB not in str(refused.value) and GITHUB[:8] not in str(refused.value)
    assert "plain text" in str(refused.value) or "too long" in str(refused.value), str(
        refused.value
    )


def test_a_reference_is_accepted_where_a_token_is_refused() -> None:
    http = {s.key: s for s in NODE_TYPES[NodeKind.HTTP].settings}
    assert http["headers"].validate("Authorization: Bearer ${secret:API_TOKEN}")
    with pytest.raises(SettingError, match="plain text"):
        http["headers"].validate(f"Authorization: Bearer {GITHUB}")
