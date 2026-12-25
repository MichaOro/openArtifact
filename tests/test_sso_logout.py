"""The session cookie ends with the browser, and a sign-out of an SSO session ends the provider's session too (ADR-194, 5.5).

The fake provider (``oidc_support``) answers discovery; nothing leaves the machine."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.config import Settings
from tests.helpers import alembic_config
from tests.oidc_support import CLIENT_ID, FakeIdp
from tests.test_sso import TOKEN, Make, _begin, _finish, _signed_in, idp, make  # noqa: F401

PROVIDER_LOGOUT = "/logout-at-provider"


def _sso_sign_in(client: TestClient, idp: FakeIdp) -> str:
    """Sign in through the provider; the ID token that was issued."""
    params = _begin(client)
    token = idp.prepare(params["nonce"])
    assert _finish(client, params).status_code == 303
    assert _signed_in(client)
    return token


def _set_cookies(response: Any) -> list[str]:
    return response.headers.get_list("set-cookie")


def _session_cookie(response: Any) -> str:
    return next(c for c in _set_cookies(response) if c.startswith("oa_session="))


# ── the cookie ──────────────────────────────────────────────────────


def test_the_token_sign_in_sets_a_session_cookie_without_max_age_or_expires(make: Make) -> None:
    client = make()
    response = client.post("/login", content=f"token={TOKEN}&next=/")
    cookie = _session_cookie(response).lower()
    assert "max-age" not in cookie and "expires" not in cookie
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_the_sso_sign_in_sets_a_session_cookie_without_max_age_or_expires(
    make: Make, idp: FakeIdp
) -> None:
    client = make()
    params = _begin(client)
    idp.prepare(params["nonce"])
    cookie = _session_cookie(_finish(client, params)).lower()
    assert "max-age" not in cookie and "expires" not in cookie


def test_the_opt_in_setting_makes_the_cookie_last_as_long_as_the_session(make: Make) -> None:
    client = make(session_cookie_persistent=True, session_max_days=3)
    cookie = _session_cookie(client.post("/login", content=f"token={TOKEN}&next=/"))
    assert f"Max-Age={3 * 24 * 3600}" in cookie


def test_the_opt_in_setting_applies_to_the_sso_sign_in_too(make: Make, idp: FakeIdp) -> None:
    client = make(session_cookie_persistent=True)
    params = _begin(client)
    idp.prepare(params["nonce"])
    assert "Max-Age=" in _session_cookie(_finish(client, params))


# ── the sign-out ────────────────────────────────────────────────────


def test_an_sso_sign_out_goes_to_the_end_session_endpoint_with_the_id_token_hint(
    make: Make, idp: FakeIdp
) -> None:
    idp.discovery_changes = {"end_session_endpoint": f"{idp.issuer}{PROVIDER_LOGOUT}"}
    client = make(public_url="https://oa.example.org/")
    token = _sso_sign_in(client, idp)
    out = client.post("/logout")
    assert out.status_code == 303
    target = urlsplit(out.headers["location"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == f"{idp.issuer}{PROVIDER_LOGOUT}"
    query = {k: v[0] for k, v in parse_qs(target.query).items()}
    assert query == {
        "id_token_hint": token,
        "post_logout_redirect_uri": "https://oa.example.org/login",
        "client_id": CLIENT_ID,
    }
    assert out.headers["cache-control"] == "no-store"
    assert out.headers["clear-site-data"] == '"cache"'
    assert not _signed_in(client)  # the local session ended too


def test_the_id_token_is_in_no_response_but_the_redirect_to_the_provider(
    make: Make, idp: FakeIdp
) -> None:
    idp.discovery_changes = {"end_session_endpoint": f"{idp.issuer}{PROVIDER_LOGOUT}"}
    client = make()
    params = _begin(client)
    token = idp.prepare(params["nonce"])
    seen = [_finish(client, params), client.get("/"), client.get("/api/providers")]
    out = client.post("/logout")
    seen += [client.get("/login"), client.get("/api/sessions")]
    for response in seen:
        assert token not in response.text
        assert all(token not in value for value in response.headers.values())
        assert all(token not in value for value in _set_cookies(response))
    assert token not in out.text
    assert all(token not in c for c in _set_cookies(out))
    assert [k for k, v in out.headers.items() if token in v] == ["location"]


def test_the_id_token_is_cleared_from_the_row_when_the_session_ends(
    make: Make, idp: FakeIdp, migrated_settings: Settings
) -> None:
    idp.discovery_changes = {"end_session_endpoint": f"{idp.issuer}{PROVIDER_LOGOUT}"}
    client = make()
    token = _sso_sign_in(client, idp)
    db = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id_token_hint FROM browser_sessions").fetchall() == [(token,)]
    client.post("/logout")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id_token_hint FROM browser_sessions").fetchall() == [(None,)]


def test_without_an_end_session_endpoint_the_configured_logout_address_is_used(
    make: Make, idp: FakeIdp
) -> None:
    client = make(sso_logout_url="https://sso.example.org/logout")
    token = _sso_sign_in(client, idp)
    out = client.post("/logout")
    assert out.headers["location"] == "https://sso.example.org/logout"
    assert token not in str(
        out.headers
    )  # the hint goes only to a discovered endpoint with its parameters


def test_the_discovered_endpoint_wins_over_the_configured_address(make: Make, idp: FakeIdp) -> None:
    idp.discovery_changes = {"end_session_endpoint": f"{idp.issuer}{PROVIDER_LOGOUT}"}
    client = make(sso_logout_url="https://sso.example.org/logout")
    _sso_sign_in(client, idp)
    assert client.post("/logout").headers["location"].startswith(idp.issuer + PROVIDER_LOGOUT)


def test_with_neither_the_sign_out_is_local_and_the_login_page_says_so(
    make: Make, idp: FakeIdp
) -> None:
    client = make()
    _sso_sign_in(client, idp)
    out = client.post("/logout")
    assert out.status_code == 303 and out.headers["location"] == "/login?signed_out=sso"
    assert not _signed_in(client)
    page = client.get(out.headers["location"])
    assert "may still be active" in page.text
    assert "may still be active" not in client.get("/login").text


def test_an_unusable_logout_address_is_ignored(make: Make, idp: FakeIdp) -> None:
    client = make(sso_logout_url="javascript:alert(1)")
    _sso_sign_in(client, idp)
    assert client.post("/logout").headers["location"] == "/login?signed_out=sso"


def test_an_end_session_endpoint_on_another_origin_is_not_followed(
    make: Make, idp: FakeIdp
) -> None:
    idp.discovery_changes = {"end_session_endpoint": "https://evil.example/logout"}
    client = make()
    # the discovery document is refused as a whole, so there is no sign-in that could later leave for that address
    assert client.get("/login/sso").status_code == 502
    assert not _signed_in(client)


def test_a_token_session_signs_out_locally(make: Make, idp: FakeIdp) -> None:
    idp.discovery_changes = {"end_session_endpoint": f"{idp.issuer}{PROVIDER_LOGOUT}"}
    client = make(sso_logout_url="https://sso.example.org/logout")
    client.post("/login", content=f"token={TOKEN}&next=/")
    assert _signed_in(client)
    out = client.post("/logout")
    assert out.status_code == 303 and out.headers["location"] == "/login"
    assert out.headers["clear-site-data"] == '"cache"'
    assert not _signed_in(client)


def test_the_provider_being_down_at_sign_out_still_ends_the_local_session(
    make: Make, idp: FakeIdp
) -> None:
    client = make()
    _sso_sign_in(client, idp)
    idp.close()
    out = client.post("/logout")
    assert out.headers["location"] == "/login?signed_out=sso"
    assert not _signed_in(client)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_notice_exists_in_both_languages(language: str) -> None:
    from openartifact.i18n import t

    assert t("login.sso_still_active", language) != "login.sso_still_active"


# ── the migration ───────────────────────────────────────────────────


def test_the_migration_adds_and_removes_the_column_and_keeps_the_rows(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0112")
    insert = (
        "INSERT INTO browser_sessions (id, secret_hash, binding, kind, created_at, last_seen_at, expires_at) "
        "VALUES ('s1', 'h', 'b', 'token', '2026-01-01', '2026-01-01', '2027-01-01')"
    )
    with sqlite3.connect(db) as conn:
        conn.execute(insert)
    command.upgrade(alembic_config(), "0113")
    with sqlite3.connect(db) as conn:
        assert "id_token_hint" in {
            r[1] for r in conn.execute("PRAGMA table_info(browser_sessions)")
        }
        assert conn.execute("SELECT id, id_token_hint FROM browser_sessions").fetchall() == [
            ("s1", None)
        ]
    command.downgrade(alembic_config(), "0112")
    with sqlite3.connect(db) as conn:
        assert "id_token_hint" not in {
            r[1] for r in conn.execute("PRAGMA table_info(browser_sessions)")
        }
        assert conn.execute("SELECT id FROM browser_sessions").fetchall() == [("s1",)]
