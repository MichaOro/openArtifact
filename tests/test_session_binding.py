"""The page binding (``session_binding.py``, ADR-194): a page of a signed-in browser says which session and person it was written for, masked
per response, and ``GET /api/session`` tells whether that is the session and person of the request now."""

from __future__ import annotations

import base64
import re
import sqlite3
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import identity, session_binding
from openartifact.app import _create_app
from openartifact.config import Settings

TOKEN = "s3cure-token-" + "x" * 30
SECRET = "k" * 40
META = re.compile(r'<meta name="oa-binding" content="([^"]*)">')


# ── the value ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_binding_differs_per_person_and_per_session_and_per_key() -> None:
    base = session_binding.binding(SECRET, "s1", "owner")
    assert base == session_binding.binding(SECRET, "s1", "owner")
    assert base != session_binding.binding(SECRET, "s2", "owner")
    assert base != session_binding.binding(SECRET, "s1", "other")
    assert base != session_binding.binding("j" * 40, "s1", "owner")
    # the separator cannot move a character from one part to the other
    assert session_binding.binding(SECRET, "a:b", "c") != session_binding.binding(SECRET, "a", "b:c")


def test_the_masked_value_differs_every_time_and_unmasks_to_the_same_binding() -> None:
    value = session_binding.binding(SECRET, "s1", "owner")
    first, second = session_binding.mask(value), session_binding.mask(value)
    assert first != second
    assert session_binding.unmask(first) == value == session_binding.unmask(second)
    # no part of the masked text is the binding itself
    assert base64.urlsafe_b64encode(value).decode().rstrip("=") not in first + second


@pytest.mark.parametrize("junk", ["", "x", "a.b", "a.b.c", "!!.!!", "A" * 200, "AAAA.AAAA"])
def test_a_text_that_is_not_a_masked_value_is_not_one(junk: str) -> None:
    assert session_binding.unmask(junk) is None
    assert not session_binding.belongs(SECRET, "s1", "owner", junk)


def test_belongs_is_true_only_for_the_session_and_person_it_was_made_for() -> None:
    masked = session_binding.page_value(SECRET, "s1", "owner")
    assert session_binding.belongs(SECRET, "s1", "owner", masked)
    assert not session_binding.belongs(SECRET, "s2", "owner", masked)
    assert not session_binding.belongs(SECRET, "s1", "other", masked)


# ── the pages and the endpoint ──────────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def make(migrated_settings: Settings) -> Generator[Callable[..., TestClient], None, None]:
    clients: list[TestClient] = []

    def build(secured: bool = True, **changes: Any) -> TestClient:
        base = {"api_token": TOKEN, "secret_key": SECRET} if secured else {}
        client = TestClient(_create_app(migrated_settings.model_copy(update=base | changes)))
        client.__enter__()
        clients.append(client)
        return client

    yield build
    for client in reversed(clients):
        client.__exit__(None, None, None)


def _sign_in(client: TestClient) -> None:
    response = client.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
    assert response.status_code == 303


def _session_ids(client: TestClient) -> list[str]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return [str(r[0]) for r in db.execute("SELECT id FROM browser_sessions ORDER BY created_at")]


def _page_value(client: TestClient, path: str = "/") -> str:
    page = client.get(path, headers={"accept": "text/html"})
    assert page.status_code == 200
    found = META.findall(page.text)
    assert len(found) == 1
    return found[0]


def test_a_page_of_a_signed_in_browser_carries_a_fresh_masked_binding_of_its_session(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    _sign_in(client)
    (session_id,) = _session_ids(client)
    first, second = _page_value(client), _page_value(client)
    assert first != second
    expected = session_binding.binding(SECRET, session_id, "owner")
    assert session_binding.unmask(first) == expected == session_binding.unmask(second)
    # the unmasked value, in any common text form, and the session id are in no page
    page = client.get("/", headers={"accept": "text/html"}).text
    for form in (
        expected.hex(),
        base64.urlsafe_b64encode(expected).decode().rstrip("="),
        base64.b64encode(expected).decode().rstrip("="),
        session_id,
    ):
        assert form not in page


def test_another_sign_in_gives_another_binding_and_a_page_of_the_first_is_refused(
    make: Callable[..., TestClient],
) -> None:
    first = make()
    _sign_in(first)
    old = _page_value(first)
    second = make()
    _sign_in(second)  # another browser session of the same person
    new = _page_value(second)
    assert session_binding.unmask(old) != session_binding.unmask(new)
    probe = {session_binding.HEADER: old}
    assert second.get("/api/session", headers=probe).status_code == 409
    assert second.get("/api/session", headers={session_binding.HEADER: new}).status_code == 204


def test_the_endpoint_answers_204_for_its_own_page_409_for_a_foreign_one_and_401_without_a_session(
    make: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make()
    anonymous = make()
    _sign_in(client)
    value = _page_value(client)
    own = client.get("/api/session", headers={session_binding.HEADER: value})
    assert own.status_code == 204
    assert "no-store" in own.headers["cache-control"]
    assert client.get("/api/session").status_code == 204  # no header: as before
    for junk in ("", "x.y", "A" * 300):
        refused = client.get("/api/session", headers={session_binding.HEADER: junk})
        assert refused.status_code == 409
        assert "no-store" in refused.headers["cache-control"]
    assert anonymous.get("/api/session", headers={session_binding.HEADER: value}).status_code == 401
    # another person signed in on the same session: the page written for the first person is refused
    monkeypatch.setattr(
        identity, "default_resolver", lambda evidence: identity.ActingPerson("other", "Other")
    )
    assert client.get("/api/session", headers={session_binding.HEADER: value}).status_code == 409


def test_a_revoked_session_is_a_401_whatever_the_binding(make: Callable[..., TestClient]) -> None:
    client = make()
    _sign_in(client)
    value = _page_value(client)
    client.post("/logout", follow_redirects=False)
    assert client.get("/api/session", headers={session_binding.HEADER: value}).status_code == 401


def test_open_mode_has_no_binding_in_any_page_and_answers_204(
    make: Callable[..., TestClient],
) -> None:
    client = make(secured=False)
    page = client.get("/", headers={"accept": "text/html"})
    assert page.status_code == 200
    assert "oa-binding" not in page.text
    assert client.get("/api/session").status_code == 204
    assert client.get("/api/session", headers={session_binding.HEADER: "a.b"}).status_code == 204


def test_the_login_page_carries_no_binding(make: Callable[..., TestClient]) -> None:
    client = make()
    page = client.get("/login?next=%2F%3Fq%3Dreflected")
    assert page.status_code == 200
    assert "oa-binding" not in page.text
