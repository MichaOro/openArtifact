"""The masking of an external agent's git token (ADR-116): its Base64 form inside an HTTP Basic header is a different string."""

from __future__ import annotations

import base64

import pytest

from openartifact.credentials.refs import git_header_values, mask_text

TOKEN = "ghp_TOKENTOKENTOKEN0123456789"


@pytest.mark.parametrize("user", ["x-access-token", "oauth2", "git"])
def test_the_base64_of_user_and_token_is_masked_in_a_header_and_by_itself(user: str) -> None:
    pair = base64.b64encode(f"{user}:{TOKEN}".encode()).decode()
    trace = f"> Authorization: Basic {pair}\n< HTTP/1.1 200 OK\nextraheader=Authorization: Basic {pair.rstrip('=')}"
    masked = mask_text(trace, git_header_values(TOKEN))
    assert pair not in masked and pair.rstrip("=") not in masked and TOKEN not in masked
    assert masked.count("***") == 2 and "HTTP/1.1 200 OK" in masked


def test_masking_the_token_alone_is_not_enough_for_the_header() -> None:
    """The reason for ``git_header_values``: with a user name of 7 characters the Base64 of the pair does not contain the token's own."""
    pair = base64.b64encode(f"oauth2:{TOKEN}".encode()).decode()
    assert pair in mask_text(f"Authorization: Basic {pair}", [TOKEN])


def test_the_token_itself_and_its_other_encodings_are_still_masked() -> None:
    text = f"{TOKEN} {base64.b64encode(TOKEN.encode()).decode()}"
    assert mask_text(text, git_header_values(TOKEN)) == "*** ***"
