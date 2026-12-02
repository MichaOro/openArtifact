"""The connection tests of the credential types (ADR-051): what each says when the system accepts, refuses or cannot be reached, and that no
message repeats the value. The request itself is replaced at the edge of the module (the address guard has its own tests)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from openartifact.agents import client
from openartifact.credentials import testing
from openartifact.engine.http_runner import AddressRefusedError, ConnectFailedError
from openartifact.engine.postgres_runner import PostgresError

VALUE = "s3cret-value"


class Exchange:
    """What ``guarded_exchange`` is replaced with: answers with a status and a body, or raises; remembers the request."""

    def __init__(self, status: int = 200, text: str = "{}", error: Exception | None = None) -> None:
        self.status, self.text, self.error = status, text, error
        self.sent: list[tuple[str, str, dict[str, str], bool]] = []

    async def __call__(
        self, method: str, url: str, headers: dict[str, str], body: Any, **kw: Any
    ) -> Any:
        self.sent.append((method, url, headers, kw["allow_private"]))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status=self.status, text=self.text)


async def _test(
    type_id: str, settings: dict[str, Any] | None = None, **kw: bool
) -> tuple[bool, str]:
    return await testing.test_connection(
        type_id, VALUE, settings or {}, allow_private=kw.get("allow_private", False)
    )


# ── GitHub ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("status", "text", "ok", "message"),
    [
        (200, '{"login": "octo"}', True, "GitHub accepted the token (user octo)"),
        (200, "not json", True, "GitHub accepted the token"),
        (200, '{"name": "no login"}', True, "GitHub accepted the token"),
        (401, "", False, "GitHub refused the token (HTTP 401)"),
        (403, "", False, "GitHub refused the token (HTTP 403)"),
        (502, "", False, "GitHub answered HTTP 502"),
    ],
)
async def test_the_github_test_says_what_the_server_answered(
    monkeypatch: pytest.MonkeyPatch, status: int, text: str, ok: bool, message: str
) -> None:
    exchange = Exchange(status, text)
    monkeypatch.setattr(testing, "guarded_exchange", exchange)
    assert await _test("github_pat") == (ok, message)
    ((method, url, headers, _),) = exchange.sent
    assert (method, url) == ("GET", "https://api.github.com/user")
    assert headers["Authorization"] == f"Bearer {VALUE}" and VALUE not in url


async def test_the_github_test_goes_to_a_server_of_its_own_and_only_it_may_be_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exchange = Exchange()
    monkeypatch.setattr(testing, "guarded_exchange", exchange)
    await _test("github_pat", {"base_url": " http://10.0.0.5/api/v3/ "}, allow_private=True)
    await _test("github_pat", {}, allow_private=True)
    assert [(url, private) for _, url, _, private in exchange.sent] == [
        ("http://10.0.0.5/api/v3/user", True),
        ("https://api.github.com/user", False),  # the public service never gets a private address
    ]


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AddressRefusedError("private address"), "GitHub could not be reached: private address"),
        (ConnectFailedError("no route"), "GitHub could not be reached: no route"),
        (ValueError("bad url"), "GitHub could not be reached: bad url"),
        (TimeoutError("slow"), "GitHub could not be reached (TimeoutError)"),
    ],
)
async def test_a_github_server_that_cannot_be_reached_is_a_failed_test_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, error: Exception, message: str
) -> None:
    monkeypatch.setattr(testing, "guarded_exchange", Exchange(error=error))
    assert await _test("github_pat") == (False, message)


async def test_a_long_reason_is_cut_at_200_characters() -> None:
    # the guard's own words may be long; the test keeps the answer short
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(testing, "guarded_exchange", Exchange(error=ValueError("x" * 500)))
        ok, message = await _test("github_pat")
    assert ok is False and len(message) == 200


# ── Tavily: the refusals of the address and the network ──────────────


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AddressRefusedError("blocked"), "Tavily could not be reached: blocked"),
        (OSError("down"), "Tavily could not be reached (OSError)"),
    ],
)
async def test_a_tavily_that_cannot_be_reached_is_a_failed_test_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, error: Exception, message: str
) -> None:
    monkeypatch.setattr(testing, "guarded_exchange", Exchange(error=error))
    assert await _test("tavily_api_key") == (False, message)


# ── OpenRouter and OpenAI-compatible endpoints ───────────────────────


async def test_openrouter_accepts_a_key_its_check_lets_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[client.Endpoint] = []

    async def accepted(endpoint: client.Endpoint, *, timeout: float) -> None:
        seen.append(endpoint)

    monkeypatch.setattr(testing.client, "check_key", accepted)
    assert await _test("openrouter_api_key") == (True, "OpenRouter accepted the key")
    assert seen[0].base_url == client.OPENROUTER_URL and seen[0].api_key == VALUE


async def test_openrouter_says_in_its_own_words_why_a_key_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refused(endpoint: client.Endpoint, *, timeout: float) -> None:
        raise client.ProviderError("The key was refused (HTTP 401)", status=401)

    monkeypatch.setattr(testing.client, "check_key", refused)
    assert await _test("openrouter_api_key") == (False, "The key was refused (HTTP 401)")


async def test_an_endpoint_without_an_address_is_asked_for_one_before_anything_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def never(*args: Any, **kw: Any) -> Any:
        raise AssertionError("nothing may be sent without an address")

    monkeypatch.setattr(testing.client, "list_models", never)
    for settings in ({}, {"base_url": "  "}):
        assert await _test("openai_compatible_api_key", settings) == (
            False,
            "Give the address of the endpoint to test the key",
        )


@pytest.mark.parametrize(
    ("models", "message"),
    [
        ([("a", "A")], "The endpoint accepted the key and lists 1 model"),
        ([("a", "A"), ("b", "B")], "The endpoint accepted the key and lists 2 models"),
        ([], "The endpoint accepted the key and lists 0 models"),
    ],
)
async def test_an_endpoint_that_lists_models_accepts_the_key_and_says_how_many(
    monkeypatch: pytest.MonkeyPatch, models: list[tuple[str, str]], message: str
) -> None:
    seen: list[client.Endpoint] = []

    async def listed(endpoint: client.Endpoint, *, timeout: float) -> list[tuple[str, str]]:
        seen.append(endpoint)
        return models

    monkeypatch.setattr(testing.client, "list_models", listed)
    assert await _test("openai_compatible_api_key", {"base_url": "http://llm.local/v1/"}) == (
        True,
        message,
    )
    assert seen[0].base_url == "http://llm.local/v1" and seen[0].api_key == VALUE


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (
            client.NoModelListError("404"),
            "The endpoint has no model list to test the key against",
        ),
        (client.ProviderError("The endpoint refused the key" + "!" * 300), None),
    ],
)
async def test_an_endpoint_that_cannot_confirm_the_key_says_why(
    monkeypatch: pytest.MonkeyPatch, error: Exception, message: str | None
) -> None:
    async def failing(endpoint: client.Endpoint, *, timeout: float) -> Any:
        raise error

    monkeypatch.setattr(testing.client, "list_models", failing)
    ok, said = await _test("openai_compatible_api_key", {"base_url": "http://llm.local/v1"})
    assert ok is False
    assert said == (message or str(error)[:200]) and len(said) <= 200


# ── Postgres ─────────────────────────────────────────────────────────


async def test_a_database_that_answers_is_accepted_and_one_that_cannot_run_the_probe_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, bool]] = []

    async def run(url: str, sql: str, *, allow_private: bool, **kw: Any) -> Any:
        calls.append((sql, allow_private))
        if "refuse" in url:
            raise PostgresError("The database refused the login" + "." * 300)

    monkeypatch.setattr(testing, "run_query", run)
    assert await testing.test_connection(
        "postgres_connection", "postgresql://ok", {}, allow_private=True
    ) == (
        True,
        "The database accepted the connection",
    )
    assert calls == [("SELECT 1", True)]
    ok, message = await testing.test_connection(
        "postgres_connection", "postgresql://refuse", {}, allow_private=False
    )
    assert (
        ok is False and message.startswith("The database refused the login") and len(message) == 200
    )
