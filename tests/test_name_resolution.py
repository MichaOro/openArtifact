"""A failing name lookup of the guarded HTTP path: one more try when it is temporary, a clear answer, a log line."""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import http_runner
from openartifact.engine.http_runner import AddressRefusedError, vetted_addresses
from tests import test_agent_tools_run as flows
from tests.agent_support import FakeLlm, completion, make_agent, make_provider, put_secret
from tests.test_agent_tools_run import run_and_step, tool_answer, tool_flow

api = flows.api  # the fixtures of the agent tool runs, used by name
llm = flows.llm

PUBLIC = "93.184.216.34"
SECRET = "kn-secret-key-98765"

AGAIN = socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
NONAME = socket.gaierror(socket.EAI_NONAME, "Name or service not known")


class Lookups:
    """A stand-in for ``socket.getaddrinfo`` that raises the given errors in turn, then answers with ``PUBLIC``."""

    def __init__(self, *errors: BaseException) -> None:
        self.real = socket.getaddrinfo
        self.errors = list(errors)
        self.calls: list[str] = []

    def __call__(self, host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        if host in ("127.0.0.1", "localhost"):  # the fake model of the same test
            return self.real(host, port, *args, **kwargs)
        self.calls.append(host)
        if self.errors:
            raise self.errors.pop(0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port))]


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_runner, "RESOLVE_RETRY_PAUSE", 0)


def lookups(monkeypatch: pytest.MonkeyPatch, *errors: BaseException) -> Lookups:
    fake = Lookups(*errors)
    monkeypatch.setattr(socket, "getaddrinfo", fake)
    return fake


async def test_a_temporary_failure_is_tried_once_more_and_then_succeeds(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake = lookups(monkeypatch, AGAIN)
    with caplog.at_level(logging.WARNING, logger="openartifact.engine.http_runner"):
        found = await vetted_addresses("api.example.org", 443, False)
    assert found == [ipaddress.ip_address(PUBLIC)]
    assert len(fake.calls) == 2  # the first lookup failed, the second one answered
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert "api.example.org" in record.getMessage() and "EAI_AGAIN" in record.getMessage()


async def test_a_temporary_failure_twice_gives_up_after_two_lookups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = lookups(monkeypatch, AGAIN, AGAIN, AGAIN)
    with pytest.raises(AddressRefusedError, match=r"'api\.example\.org'.*EAI_AGAIN"):
        await vetted_addresses("api.example.org", 443, False)
    assert len(fake.calls) == 2  # one more try, not a loop


async def test_a_final_failure_is_tried_once_and_names_the_host_and_the_kind(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake = lookups(monkeypatch, NONAME, NONAME)
    with (
        caplog.at_level(logging.WARNING, logger="openartifact.engine.http_runner"),
        pytest.raises(AddressRefusedError) as raised,
    ):
        await vetted_addresses("nowhere.example.org", 443, False)
    assert len(fake.calls) == 1
    assert (
        str(raised.value)
        == "The host name 'nowhere.example.org' could not be resolved (getaddrinfo: EAI_NONAME, Name or service not known)"
    )
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and record.exc_info is not None
    assert record.exc_info[1] is NONAME  # the original exception is kept for the container log
    assert "nowhere.example.org" in record.getMessage()


async def test_a_host_with_an_at_sign_is_not_written_out(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A password with an ``@`` in a connection URL is cut at the first one; the rest of it ends up in the host."""
    lookups(monkeypatch, NONAME)
    with (
        caplog.at_level(logging.WARNING, logger="openartifact.engine.http_runner"),
        pytest.raises(AddressRefusedError) as raised,
    ):
        await vetted_addresses("xyzzy42@db.example.org", 5432, False)
    assert (
        str(raised.value)
        == "The host name (not shown: it contains '@') could not be resolved (getaddrinfo: EAI_NONAME, Name or service not known)"
    )
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and record.exc_info is not None
    assert "xyzzy42" not in caplog.text and "db.example.org" not in caplog.text


async def test_the_password_of_a_connection_url_is_not_in_the_failure_of_its_host(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from openartifact.engine.postgres_runner import PostgresError, run_query

    lookups(monkeypatch, NONAME)
    with (
        caplog.at_level(logging.WARNING, logger="openartifact.engine.http_runner"),
        pytest.raises(PostgresError) as raised,
    ):
        await run_query("postgresql://app:first@xyzzy42@db.example.org/tickets", "SELECT 1")
    assert "xyzzy42" not in str(raised.value) and "xyzzy42" not in caplog.text
    assert "'@'" in str(raised.value)


async def test_a_name_the_resolver_cannot_take_is_named_by_its_exception_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = lookups(monkeypatch, UnicodeError("label too long"))
    with pytest.raises(AddressRefusedError, match=r"getaddrinfo: UnicodeError, label too long"):
        await vetted_addresses("x.example.org", 443, False)
    assert len(fake.calls) == 1


# ── the whole way: a model calls the Keenable tool during a run ───────


def _keenable_tool() -> tuple[str, str, dict[str, Any]]:
    config = {"secret": "KEENABLE_KEY", "parameters": "", "timeout_seconds": 5}
    return ("keenable_search", "Keenable Search", config)


def _service(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The search service: what the connection below the lookup is asked to send and the answer it gives."""
    sent: list[dict[str, Any]] = []
    real = http_runner._exchange

    async def exchange(
        method: str,
        url: str,
        scheme: str,
        host: str,
        port: int,
        headers: Any,
        body: Any,
        addresses: Any,
        *rest: Any,
    ) -> Any:
        if host != "api.keenable.ai":  # the fake model of the same test is reached for real
            return await real(method, url, scheme, host, port, headers, body, addresses, *rest)
        sent.append(
            {"method": method, "url": url, "addresses": addresses, "body": body, "headers": headers}
        )
        answer = (
            {"results": [{"url": "https://example.org/a", "title": "A", "content": "page text"}]}
            if url.endswith("/fetch")
            else {
                "query": "q",
                "mode": "pro",
                "results": [{"title": "A", "url": "https://example.org/a"}],
            }
        )
        return SimpleNamespace(status=200, text=json.dumps(answer), headers={}, truncated=False)

    monkeypatch.setattr(http_runner, "_exchange", exchange)
    return sent


def _run_keenable(
    api: TestClient, llm: FakeLlm, caplog: pytest.LogCaptureFixture
) -> tuple[dict[str, Any], dict[str, Any]]:
    make_provider(api, llm)
    put_secret(api, "KEENABLE_KEY", SECRET)
    pipeline = tool_flow(api, make_agent(api), [_keenable_tool()])
    llm.script = [
        (200, tool_answer(("c1", "Keenable_Search", {"mode": "search", "query": "epic gaps"}))),
        (200, completion("Found one source")),
    ]
    with caplog.at_level(logging.WARNING, logger="openartifact.engine.http_runner"):
        return run_and_step(api, pipeline, "done")


def test_a_run_with_a_blip_in_the_lookup_gets_its_search_result(
    api: TestClient,
    llm: FakeLlm,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake = lookups(monkeypatch, AGAIN)
    sent = _service(monkeypatch)
    step, read = _run_keenable(api, llm, caplog)
    assert step["output"] == "Found one source"
    assert fake.calls == ["api.keenable.ai", "api.keenable.ai"]  # the right host, twice
    assert sent[0]["url"] == "https://api.keenable.ai/v1/search"
    assert json.loads(sent[0]["body"]) == {
        "query": "epic gaps",
        "max_results": 5,
        "snippet_max_length": 500,
    }
    second = llm.completions()[1]["json"]["messages"][-1]
    assert (
        second["role"] == "tool" and "example.org/a" in second["content"]
    )  # the model got the result
    (call,) = read["detail"]["turns"][0]["tool_calls"]
    assert call["error"] is False
    assert SECRET not in json.dumps(read) and SECRET not in caplog.text


def test_a_run_with_a_missing_host_tells_the_model_the_host_and_the_kind(
    api: TestClient,
    llm: FakeLlm,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake = lookups(monkeypatch, NONAME, NONAME)
    _service(monkeypatch)
    _, read = _run_keenable(api, llm, caplog)
    assert len(fake.calls) == 1
    (call,) = read["detail"]["turns"][0]["tool_calls"]
    assert call["error"] is True
    assert call["result"] == (
        "Error: could not reach the search service (The host name 'api.keenable.ai' could not be "
        "resolved (getaddrinfo: EAI_NONAME, Name or service not known))"
    )
    assert SECRET not in caplog.text


def test_the_keenable_host_is_the_one_that_resolves() -> None:
    from openartifact.agents import local_tools

    assert (
        local_tools._KEENABLE_API_URL == "https://api.keenable.ai/v1"
    )  # .com does not exist in DNS (NXDOMAIN)
