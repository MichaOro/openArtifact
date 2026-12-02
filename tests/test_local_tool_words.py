"""The small rules of the local tools an agent may use (ADR-117): which secrets a tool kind names, which answers a web tool reads, how an address
is shown in an answer (never its query or its user part) and which addresses are refused as a path that climbs."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.agents import local_tools
from openartifact.models import NodeKind


@pytest.mark.parametrize(
    ("kind", "config", "names"),
    [
        (NodeKind.CODE_TOOL, {"secrets": "A_KEY\nB_KEY\n"}, ["A_KEY", "B_KEY"]),
        (NodeKind.CODE_TOOL, {}, []),
        (NodeKind.POSTGRES_TOOL, {"secret": "DB_URL"}, ["DB_URL"]),
        (NodeKind.KEENABLE_SEARCH, {"secret": " SEARCH_KEY "}, ["SEARCH_KEY"]),
        (NodeKind.KEENABLE_SEARCH, {"secret": "  "}, []),
        (NodeKind.HTTP_TOOL, {"secret": "NOT_USED"}, []),  # the HTTP Request Tool uses none
    ],
)
def test_a_tool_kind_names_the_secrets_it_uses_and_the_http_tool_none(
    kind: NodeKind, config: dict[str, Any], names: list[str]
) -> None:
    assert local_tools.secret_names(kind, config) == names


@pytest.mark.parametrize(
    ("content_type", "readable"),
    [
        ("text/html; charset=utf-8", True),
        ("TEXT/PLAIN", True),
        ("application/json", True),
        ("application/vnd.api+json", True),
        ("application/atom+xml", True),
        ("image/png", False),
        ("application/pdf", False),
        ("application/zip", False),
        ("", False),
    ],
)
def test_only_texts_are_read_and_any_other_type_is_reported(
    content_type: str, readable: bool
) -> None:
    assert local_tools._is_readable(content_type) is readable


@pytest.mark.parametrize(
    ("url", "dotted"),
    [
        ("https://x.test/a/../b", True),
        ("https://x.test/./a", True),
        ("https://x.test/a/b", False),
        ("https://x.test/a..b/c", False),
        ("https://x.test/?next=/../x", False),  # the query is not the path
        ("http://[::1", False),  # an address that cannot be read has no dot segment to refuse here
    ],
)
def test_an_address_that_climbs_in_its_path_is_found(url: str, dotted: bool) -> None:
    assert local_tools._dot_segment(url) is dotted


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://user:pass@x.test/a/b?token=s3cret#frag", "https://x.test/a/b"),
        ("http://x.test:8080/p", "http://x.test:8080/p"),
        ("http://[::1", "the address"),
        ("https://x.test/" + "p" * 400, ("https://x.test/" + "p" * 400)[:300]),
    ],
)
def test_an_address_is_shown_without_its_query_or_its_user_part(url: str, shown: str) -> None:
    assert local_tools._where(url) == shown
