"""The recognition of a secret written in plain text (ADR-101): each token shape, what is not flagged, and that the finding never
repeats the text."""

from __future__ import annotations

import pytest

from openartifact.graph.secret_scan import is_placeholder, scan

GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
SHAPES = {
    "github_pat": (
        "github_pat_" + "11ABCDEFG0abcdefghij_KLMNOPQRSTUVWXYZ0123456789",
        "a GitHub token",
    ),
    "github": (GITHUB, "a GitHub token"),
    "openai": ("sk-" + "proj-Ab12Cd34Ef56Gh78Ij90Kl", "an API key of the form sk-…"),
    "aws": ("AKIA" + "IOSFODNN7EXAMPLQ", "an AWS access key id"),
    "slack": ("xoxb-" + "123456789012-abcdefABCDEF", "a Slack token"),
    "google": ("AIza" + "SyA1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q", "a Google API key"),
    "private_key": ("-----BEGIN RSA PRIVATE KEY-----\nMIIE...", "a private key"),
}


@pytest.mark.parametrize(("token", "kind"), SHAPES.values(), ids=list(SHAPES))
def test_each_token_shape_is_recognised_in_any_text(token: str, kind: str) -> None:
    assert scan(f"please use {token} for the call") == [kind]
    assert scan(token) == [kind]


def test_a_bearer_line_and_an_assignment_are_looked_for_only_where_asked() -> None:
    header = "Authorization: Bearer abcdefghijklmnop1234567890"
    assert scan(header) == []  # free prose (a prompt) is not searched for assignments
    assert scan(header, assignments=True) == ["a bearer token"]
    assert scan("password=hunter22hunter", assignments=True) == ["a value assigned to 'password'"]
    assert scan('{"api_key": "abcd1234efgh"}', assignments=True) == [
        "a value assigned to 'api_key'"
    ]
    assert scan("curl -H 'x' --data token=abcdef123456", assignments=True) == [
        "a value assigned to 'token'"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer ${secret:GITHUB}",
        "password=${secret:DB_PASSWORD}",
        "token: ${input.token}",
        "api_key={{ key }}",
        "password=$DB_PASSWORD",
        "token=xxxxxxxxxxxx",
        "token=<your-token>",
        "api_key=your-token-here",
        "password=changeme123",
        "secret=example-secret-value",
        "password=short",  # fewer than 8 characters
        "the token limit is large",
        "ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    ],
)
def test_references_placeholders_and_short_values_are_not_flagged(text: str) -> None:
    assert scan(text, assignments=True) == []


def test_several_findings_come_once_each_in_order_of_appearance() -> None:
    text = f"a {GITHUB} b {GITHUB} c AKIA{'IOSFODNN7EXAMPLQ'}"
    assert scan(text) == ["a GitHub token", "an AWS access key id"]


def test_a_finding_never_repeats_the_text() -> None:
    token = SHAPES["github"][0]
    kinds = scan(f"x {token} y", assignments=True)
    assert all(token not in kind and token[:8] not in kind for kind in kinds)


def test_what_a_placeholder_is() -> None:
    assert (
        is_placeholder("${secret:X}") and is_placeholder("<token>") and is_placeholder("********")
    )
    assert not is_placeholder("hunter22hunter")
