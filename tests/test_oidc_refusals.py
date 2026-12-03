"""What the sign-in with an OpenID Connect provider refuses before it lets anybody in (SA-17): a state cookie that is not ours or too old, a
provider document that is for another issuer or points to another address, a token endpoint that says no, and the claims of another subject.
The provider is a stand-in transport; the whole sign-in against a fake provider is in ``test_sso.py``."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from openartifact import oidc
from openartifact.config import Settings
from openartifact.oidc import Discovery, Oidc, SsoError

ISSUER = "https://idp.example.org"
KEY = "k" * 40
EXPIRED = "The sign-in expired or did not start here. Please start again."
ANOTHER_ISSUER = "The sign-in provider's document is for another issuer."
INCOMPLETE = "The sign-in provider's document is incomplete."


def _oidc(**changes: Any) -> Oidc:
    settings = Settings(  # type: ignore[call-arg]
        secret_key=KEY,
        oidc_issuer=ISSUER,
        oidc_client_id="openartifact",
        oidc_client_secret="client-secret-123456",
        _env_file=None,
        **changes,
    )
    return Oidc(settings)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _document(**changes: Any) -> dict[str, Any]:
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks",
        **changes,
    }


# ── the signed state cookie ──────────────────────────────────────────


def test_a_state_cookie_comes_back_as_it_was_sealed() -> None:
    sso = _oidc()
    assert sso._open(sso._seal({"s": "state", "i": time.time()}))["s"] == "state"


@pytest.mark.parametrize("value", [None, "", "no-dot", "a.b.c"])
def test_a_cookie_that_is_missing_or_has_the_wrong_shape_is_a_sign_in_that_did_not_start_here(
    value: str | None,
) -> None:
    with pytest.raises(SsoError, match=f"^{EXPIRED}$") as caught:
        _oidc()._open(value)
    assert caught.value.status == 401


def test_a_cookie_sealed_with_another_key_or_changed_afterwards_is_refused() -> None:
    sealed = _oidc()._seal({"s": "state", "i": time.time()})
    other = Oidc(
        Settings(  # type: ignore[call-arg]
            secret_key="o" * 40, oidc_issuer=ISSUER, _env_file=None
        )
    )
    with pytest.raises(SsoError, match=f"^{EXPIRED}$"):
        other._open(sealed)
    body, mac = sealed.split(".")
    with pytest.raises(SsoError, match=f"^{EXPIRED}$"):
        _oidc()._open(f"{body}x.{mac}")


def _forged(sso: Oidc, body: str) -> str:
    """A cookie with a valid signature over ``body`` (what a bug on our side could seal)."""
    mac = hmac.new(sso._state_key, body.encode(), hashlib.sha256).digest()
    return f"{body}.{oidc._b64(mac)}"


@pytest.mark.parametrize(
    "body",
    [
        oidc._b64(b"not json"),  # signed but not a JSON text
        oidc._b64(json.dumps(["a", "list"]).encode()),  # JSON but no object
        oidc._b64(json.dumps({"s": "x", "i": time.time() - oidc.STATE_MAX_AGE - 5}).encode()),
    ],
    # the third body holds the time of this run: its id must not (a block of the CI is chosen by test id)
    ids=["not-json", "json-but-no-object", "too-old"],
)
def test_a_cookie_that_is_signed_but_unreadable_or_too_old_is_refused(body: str) -> None:
    sso = _oidc()
    with pytest.raises(SsoError, match=f"^{EXPIRED}$"):
        sso._open(_forged(sso, body))


# ── the provider's document ──────────────────────────────────────────


async def test_the_provider_that_answers_with_an_error_or_with_no_json_is_not_reachable() -> None:
    for response in (httpx.Response(500), httpx.Response(200, text="<html>")):
        async with _client(lambda request, r=response: r) as client:  # type: ignore[misc]
            with pytest.raises(
                SsoError,
                match=r"^The sign-in provider (answered with an error|could not be reached)",
            ) as caught:
                await _oidc()._get_json(client, f"{ISSUER}/x")
        assert caught.value.status == 502


async def test_a_provider_that_cannot_be_connected_to_is_told_so() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    async with _client(refuse) as client:
        with pytest.raises(
            SsoError, match=r"^The sign-in provider could not be reached or answered wrongly\.$"
        ):
            await _oidc()._get_json(client, f"{ISSUER}/x")


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (["not", "an", "object"], ANOTHER_ISSUER),
        (_document(issuer="https://evil.example.org"), ANOTHER_ISSUER),
        (_document(authorization_endpoint="ftp://idp/authorize"), INCOMPLETE),
        (_document(authorization_endpoint=None), INCOMPLETE),
        (_document(token_endpoint=""), INCOMPLETE),
        (
            _document(token_endpoint="https://evil.example.org/token"),
            "The sign-in provider's document points to another address.",
        ),
        (
            _document(jwks_uri=["x"]),
            "The sign-in provider's document points to another address.",
        ),
    ],
)
async def test_a_provider_document_that_is_wrong_is_refused_in_plain_words(
    document: Any, message: str
) -> None:
    async with _client(lambda request: httpx.Response(200, json=document)) as client:
        with pytest.raises(SsoError, match=f"^{message}$") as caught:
            await _oidc().discover(client)
    assert caught.value.status == 502


async def test_the_secret_goes_in_the_body_only_when_the_provider_offers_no_basic_authentication() -> (
    None
):
    async def read(methods: list[str] | None) -> Discovery:
        document = _document(
            **({"token_endpoint_auth_methods_supported": methods} if methods else {})
        )
        async with _client(lambda request: httpx.Response(200, json=document)) as client:
            return await _oidc().discover(client)

    assert (await read(None)).post_auth is False
    assert (await read(["client_secret_basic", "client_secret_post"])).post_auth is False
    assert (await read(["client_secret_post"])).post_auth is True
    assert (await read(["private_key_jwt"])).post_auth is False


# ── what the browser brings back ─────────────────────────────────────


async def test_a_return_with_another_state_or_no_code_is_refused_before_the_provider_is_asked() -> (
    None
):
    sso = _oidc()
    cookie = sso._seal({"s": "right", "i": time.time()})
    with pytest.raises(
        SsoError, match=r"^The sign-in does not belong to this browser\. Please start again\.$"
    ):
        await sso.finish(cookie, "wrong", "code")
    with pytest.raises(SsoError, match=r"^The sign-in does not belong to this browser"):
        await sso.finish(cookie, None, "code")
    with pytest.raises(SsoError, match=r"^The provider sent no code\.$"):
        await sso.finish(cookie, "right", None)


async def test_a_token_endpoint_that_says_no_or_answers_wrongly_is_a_sign_in_that_is_not_accepted() -> (
    None
):
    sso = _oidc()
    found = Discovery("a", f"{ISSUER}/token", f"{ISSUER}/jwks", None, post_auth=False)
    for response in (
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, json=["x"]),
    ):
        async with _client(lambda request, r=response: r) as client:  # type: ignore[misc]
            with pytest.raises(
                SsoError, match=r"^The provider did not accept the sign-in\.$"
            ) as caught:
                await sso._exchange(client, found, "code", "verifier", "https://oa/cb")
        assert caught.value.status == 401
    async with _client(lambda request: httpx.Response(200, text="<html>")) as client:
        with pytest.raises(
            SsoError, match=r"^The sign-in provider could not be reached or answered wrongly\.$"
        ):
            await sso._exchange(client, found, "code", "verifier", "https://oa/cb")


async def test_the_client_secret_travels_as_basic_authentication_or_in_the_body() -> None:
    sso = _oidc()
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id_token": "t"})

    async with _client(answer) as client:
        basic = Discovery("a", f"{ISSUER}/token", f"{ISSUER}/jwks", None, post_auth=False)
        await sso._exchange(client, basic, "code", "verifier", "https://oa/cb")
        post = Discovery("a", f"{ISSUER}/token", f"{ISSUER}/jwks", None, post_auth=True)
        await sso._exchange(client, post, "code", "verifier", "https://oa/cb")
    pair = base64.b64encode(b"openartifact:client-secret-123456").decode()
    assert seen[0].headers["Authorization"] == f"Basic {pair}"
    assert b"client_secret" not in seen[0].content
    assert "Authorization" not in seen[1].headers
    assert b"client_secret=client-secret-123456" in seen[1].content


# ── the claims of the ID token ───────────────────────────────────────


async def test_the_claims_the_token_lacks_come_from_userinfo_only_for_the_same_subject() -> None:
    sso = _oidc()
    found = Discovery("a", "t", "j", f"{ISSUER}/userinfo", post_auth=False)
    info: dict[str, Any] = {
        "sub": "u1",
        "email": "o@example.org",
        "email_verified": True,
        "groups": ["admins"],
        "name": "never merged",
    }
    async with _client(lambda request: httpx.Response(200, json=info)) as client:
        merged = await sso._complete(client, found, {"sub": "u1"}, "access")
        assert merged == {
            "email": "o@example.org",
            "email_verified": True,
            "groups": ["admins"],
            "sub": "u1",
        }
        stranger = await sso._complete(client, found, {"sub": "someone-else"}, "access")
        assert stranger == {"sub": "someone-else"}  # another subject's claims are never merged
        # nothing lacking, no userinfo address or no access token: the provider is not asked
        full = {"sub": "u1", "email": "e", "preferred_username": "u", "groups": []}
        assert await sso._complete(client, found, full, "access") == full
        assert await sso._complete(client, found, {"sub": "u1"}, None) == {"sub": "u1"}
        none = Discovery("a", "t", "j", None, post_auth=False)
        assert await sso._complete(client, none, {"sub": "u1"}, "access") == {"sub": "u1"}


async def test_a_token_that_is_no_jwt_or_uses_a_forbidden_algorithm_is_refused() -> None:
    sso = _oidc()
    found = Discovery("a", "t", f"{ISSUER}/jwks", None, post_auth=False)
    header = oidc._b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    unsigned = f"{header}.{oidc._b64(b'{}')}."
    async with _client(lambda request: httpx.Response(200, json={"keys": []})) as client:
        for token in ("not.a.jwt", unsigned):
            with pytest.raises(
                SsoError, match=r"^The provider's ID token is not valid\.$"
            ) as caught:
                await sso._check(client, found, token, "nonce")
            assert caught.value.status == 401


async def test_a_token_whose_key_the_provider_does_not_publish_is_refused() -> None:
    sso = _oidc()
    found = Discovery("a", "t", f"{ISSUER}/jwks", None, post_auth=False)
    header = oidc._b64(json.dumps({"alg": "RS256", "kid": "unknown"}).encode())
    token = f"{header}.{oidc._b64(b'{}')}.{oidc._b64(b'sig')}"
    keys = {"keys": [{"kid": "other", "kty": "RSA"}, "not an object"]}
    async with _client(lambda request: httpx.Response(200, json=keys)) as client:
        with pytest.raises(SsoError, match=r"^The provider's ID token is not valid\.$"):
            await sso._check(client, found, token, "nonce")


def test_a_subject_in_the_list_of_users_may_come_in_whatever_it_is_called_when_names_are_not_trusted() -> (
    None
):
    sso = _oidc(oidc_allowed_users="u-123,ann", oidc_users_by_subject_only=True)
    assert sso.allowed(oidc.Identity("u-123", None, None, ())) is True
    assert (
        sso.allowed(oidc.Identity("u-999", None, "ann", ())) is False
    )  # a name may be changed at the provider
    assert _oidc(oidc_allowed_users="ann").allowed(oidc.Identity("u-999", None, "ann", ())) is True


def test_a_claim_that_is_not_what_it_should_be_gives_no_email_and_no_groups() -> None:
    identity = oidc._identity(
        {"sub": 5, "email": "a@b.c", "email_verified": "true", "preferred_username": 7, "groups": 3}
    )
    assert identity == oidc.Identity("5", None, None, ())
    one = oidc._identity({"sub": "s", "groups": "admins"})
    assert one.groups == ("admins",)
    mixed = oidc._identity(
        {"sub": "s", "groups": ["a", 3, "b"], "email": "e@x.y", "email_verified": True}
    )
    assert (mixed.groups, mixed.email) == (("a", "b"), "e@x.y")
