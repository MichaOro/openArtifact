"""An external agent through a provider maintained in the application, end to end (ADR-184, increments 4 and 5): the node of an OpenCode or a Claude Code agent, a
stand-in of the runner that runs the real job script (with its real bridge), the real relay on a Unix socket, and a stand-in provider that streams. What it shows is
the whole way of one request: the CLI of the job calls ``http://127.0.0.1:<port>/v1/chat/completions`` (OpenCode) or ``/v1/messages?beta=true`` (Claude Code) with
the token of its run, the bridge copies the bytes to the relay's socket, the relay puts the provider's key on the call, in the header the provider's record says,
and passes the provider's stream back as it comes, and the key was never in the job.

What is not covered here: the real OpenCode and Claude Code (the CLIs are stand-ins that read what the adapter wrote and call the address in it, as the CLIs do; the
real Claude Code 2.1.346 was tried against a stand-in provider on 2026-12-14, see ``test_external_adapter.py``), a real container and the read-only mount of the socket
volume (``tests/sandbox``), and a real LiteLLM.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import socket
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from openartifact.agents.external import adapter, job_script
from openartifact.agents.resolve import freeze
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits, _agent
from openartifact.relay import tokens
from openartifact.relay.app import RelayApp
from openartifact.relay.limits import RelayLimits
from openartifact.relay.server import RelayServer
from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.relay_support import SSE, Conn, Seen, StandInProvider, sse
from tests.test_external_maintained_provider import (
    EXECUTION,
    MAINTAINED,
    MODEL,
    PROVIDER_KEY,
    PROVIDERS,
    _agent_of,
    _resolve,
)

#: The CLI of the job, as OpenCode behaves towards a custom provider: it reads the provider the config names, calls its ``baseURL`` with the key of its
#: environment, and prints events. It writes down what it was given and what arrived, and tells the test when the first piece of the stream is in its hands.
STAND_IN_CLI = """#!{python}
import http.client, json, os, sys, urllib.parse

log = os.environ["FAKE_LOG"]
if sys.argv[1:] == ["--version"]:
    print("1.19.6")
    sys.exit(0)
argv = sys.argv
reference = argv[argv.index("-m") + 1]
config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
gateway = config["provider"]["custom-gateway"]
base = urllib.parse.urlsplit(gateway["options"]["baseURL"])
key = os.environ["OPENARTIFACT_GATEWAY_KEY"]
model = reference.split("/", 1)[1]
assert model in gateway["models"], (model, gateway["models"])
prompt = sys.stdin.read()
with open(log + ".env", "w") as handle:
    json.dump({{"environment": dict(os.environ), "argv": argv, "base": gateway["options"]["baseURL"]}}, handle)
headers = {{"Authorization": "Bearer " + key, "Content-Type": "application/json"}}
connection = http.client.HTTPConnection(base.hostname, base.port, timeout=30)
connection.request("GET", base.path + "/models", headers=headers)
listed = connection.getresponse()
with open(log + ".models", "w") as handle:
    handle.write(listed.read().decode())
body = json.dumps({{"model": model, "stream": True, "messages": [{{"role": "user", "content": prompt}}]}})
connection.request("POST", base.path + "/chat/completions", body=body, headers=headers)
response = connection.getresponse()
with open(log + ".status", "w") as handle:
    handle.write(str(response.status))
text, pending, announced = "", b"", False
while True:
    data = response.read1(65536)
    if not data:
        break
    pending += data
    while b"\\n\\n" in pending:
        event, _, pending = pending.partition(b"\\n\\n")
        line = event.decode().strip()
        if not line.startswith("data: ") or line == "data: [DONE]":
            continue
        text += json.loads(line[6:])["choices"][0]["delta"]["content"]
        if not announced:  # the first piece of the stream is here, while the provider still holds the rest back
            open(log + ".first", "w").write(text)
            announced = True
print(json.dumps({{"type": "step_start", "part": {{}}}}))
print(json.dumps({{"type": "text", "part": {{"text": text}}}}))
print(json.dumps({{"type": "step_finish", "part": {{"reason": "stop", "tokens": {{"input": 3, "output": 2}}, "cost": 0}}}}))
"""


#: The CLI of the job, as Claude Code behaves towards a gateway: it takes the model of ``--model``, the address of ``ANTHROPIC_BASE_URL`` (to which it adds the path),
#: the token of ``ANTHROPIC_AUTH_TOKEN`` as a bearer and its headers; asks to count tokens, streams the answer, and then makes the request of a background task with the
#: model it has for that (``ANTHROPIC_DEFAULT_HAIKU_MODEL``, which the adapter sets to the model of the run). It writes down what it was given and what arrived.
STAND_IN_CLAUDE = """#!{python}
import http.client, json, os, sys, urllib.parse

log = os.environ["FAKE_LOG"]
argv = sys.argv
model = argv[argv.index("--model") + 1]
base = urllib.parse.urlsplit(os.environ["ANTHROPIC_BASE_URL"])
token = os.environ["ANTHROPIC_AUTH_TOKEN"]
prompt = sys.stdin.read()
with open(log + ".env", "w") as handle:
    json.dump({{"environment": dict(os.environ), "argv": argv, "base": os.environ["ANTHROPIC_BASE_URL"]}}, handle)
headers = {{
    "Authorization": "Bearer " + token,
    "Content-Type": "application/json",
    "anthropic-version": "2023-06-01",
    "anthropic-beta": "claude-code-20250219,interleaved-thinking-2025-05-14",
    "x-claude-code-session-id": "6e940aed-a428-4eb3-bad0-acd1d3516230",
    "x-app": "cli",
    "user-agent": "claude-cli/2.1.346 (external, sdk-cli)",
}}
connection = http.client.HTTPConnection(base.hostname, base.port, timeout=30)


def post(path, body):
    connection.request("POST", path, body=json.dumps(body), headers=headers)
    return connection.getresponse()


counted = post(base.path + "/v1/messages/count_tokens?beta=true", {{"model": model, "messages": [{{"role": "user", "content": prompt}}]}})
with open(log + ".count", "w") as handle:
    handle.write(str(counted.status) + " " + counted.read().decode())
response = post(base.path + "/v1/messages?beta=true", {{"model": model, "max_tokens": 64, "stream": True, "messages": [{{"role": "user", "content": prompt}}]}})
with open(log + ".status", "w") as handle:
    handle.write(str(response.status))
text, pending, announced = "", b"", False
while True:
    data = response.read1(65536)
    if not data:
        break
    pending += data
    while b"\\n\\n" in pending:
        event, _, pending = pending.partition(b"\\n\\n")
        lines = [line for line in event.decode().split("\\n") if line.startswith("data: ")]
        if not lines:
            continue
        payload = json.loads(lines[0][6:])
        if payload.get("type") == "content_block_delta":
            text += payload["delta"]["text"]
            if not announced:  # the first piece of the stream is here, while the provider still holds the rest back
                open(log + ".first", "w").write(text)
                announced = True
background = post(base.path + "/v1/messages?beta=true", {{"model": os.environ["ANTHROPIC_DEFAULT_HAIKU_MODEL"], "max_tokens": 8, "messages": [{{"role": "user", "content": "title"}}]}})
with open(log + ".background", "w") as handle:
    handle.write(str(background.status) + " " + background.read().decode())
print(json.dumps({{"type": "system", "subtype": "init", "claude_code_version": "2.1.346", "model": model}}))
print(json.dumps({{"type": "result", "subtype": "success", "is_error": background.status != 200 or response.status != 200, "result": text, "num_turns": 1, "total_cost_usd": 0, "usage": {{"input_tokens": 3, "output_tokens": 2}}, "permission_denials": []}}))
"""


@pytest.fixture
def directory() -> Iterator[Path]:
    """A directory with a short path: a Unix socket path has at most 107 bytes (a pytest directory may be longer)."""
    path = Path(tempfile.mkdtemp(prefix="oa-e2e-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class JobScriptRunner:
    """A stand-in of the runner that does what the runner does for the job of an external agent, without a container: it runs the job's own program, the real
    job script, on the order of the job with the secrets of the job as its environment. Only the CLI's path is changed (there is no ``/tools`` here)."""

    name = "job-script"

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: Any,
        *,
        source: str = STAND_IN_CLI,
        environment: dict[str, str] | None = None,
    ) -> None:
        self.tmp_path, self.monkeypatch, self.capfd = tmp_path, monkeypatch, capfd
        self.jobs: list[Job] = []
        self.environment = environment or {}
        self.cli = tmp_path / "cli"
        self.cli.write_text(source.format(python=sys.executable))
        self.cli.chmod(0o755)
        self.log = str(tmp_path / "fake")
        (tmp_path / "workspace").mkdir()

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        order = json.loads(job.context_json or "{}")
        order["cli"]["argv"] = [str(self.cli), *order["cli"]["argv"][1:]]
        order["cli"]["version_argv"] = [str(self.cli), "--version"]
        order["cli"]["env"]["FAKE_LOG"] = self.log
        order["cli"]["env"].update(
            self.environment
        )  # (a test that wants the CLI to ask for a model of its own)
        order["cli"]["cwd"] = str(
            self.tmp_path / "workspace"
        )  # (no repository: the run's own directory)
        (self.tmp_path / "order.json").write_text(json.dumps(order))
        patch = self.monkeypatch
        patch.setattr(job_script, "ORDER_PATH", str(self.tmp_path / "order.json"))
        patch.setattr(job_script, "HOME", str(self.tmp_path))
        patch.setattr(job_script, "WORKSPACE", str(self.tmp_path / "workspace"))
        patch.setattr(job_script, "make_undumpable", lambda: False)  # not this test process
        patch.setenv("AGENT_MODEL_KEY", job.env["AGENT_MODEL_KEY"])
        code = await asyncio.to_thread(
            job_script.main
        )  # the relay runs in this loop: the job lives in a thread beside it
        out = self.capfd.readouterr().out
        return JobOutcome(
            exit_code=code, stdout=StreamOutput(head=out, tail=out[-8192:]), stderr=StreamOutput()
        )

    def seen(self, name: str) -> str:
        return Path(f"{self.log}.{name}").read_text()


class Closed:
    """The counters of every token the node closed (what the owner of the tokens says of the run)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.counters: list[Any] = []
        real = tokens.close

        def close(token: str) -> Any:
            counters = real(token)
            self.counters.append(counters)
            return counters

        monkeypatch.setattr(tokens, "close", close)


@pytest.fixture
async def relay(
    directory: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Path, StandInProvider, Any]]:
    """The real relay on a socket in the directory the job script takes for the relay's volume, in front of a stand-in provider. The first piece of a stream
    the provider sends is held back from the second until the CLI says it has the first (``.first``), which a way that buffers could not."""
    monkeypatch.setattr(job_script, "RELAY_MOUNT", str(directory))
    monkeypatch.setattr(adapter, "RELAY_SOCKET", f"{directory}/relay.sock")
    monkeypatch.setattr(adapter, "RELAY_PORT", _free_port())
    held: dict[str, Any] = {"first_seen_by_the_cli": None, "ack_path": directory / "never"}

    async def hold_back() -> None:
        acknowledged: Path = held["ack_path"]
        for _ in range(
            400
        ):  # up to 10 s for the CLI to have the first piece (it writes the file when it has)
            if acknowledged.exists():
                break
            await asyncio.sleep(0.025)
        held["first_seen_by_the_cli"] = acknowledged.exists()

    async def handler(seen: Seen, conn: Conn) -> None:
        if seen.path == "/v1/messages/count_tokens":  # Claude Code's
            await conn.reply(200, {"content-type": "application/json"}, b'{"input_tokens": 12}')
            return
        if (
            seen.path == "/v1/messages"
        ):  # Claude Code's: the Messages API, as a stream or, for a background task, whole
            asked = json.loads(seen.body)
            if not asked.get("stream"):
                done = {"id": "msg_2", "type": "message", "role": "assistant", "model": asked["model"], "content": [{"type": "text", "text": "Title"}], "stop_reason": "end_turn", "usage": {"input_tokens": 1, "output_tokens": 1}}  # fmt: skip
                await conn.reply(
                    200, {"content-type": "application/json"}, json.dumps(done).encode()
                )
                return
            await conn.start(200, {"content-type": SSE, "request-id": "req_e2e"})
            await conn.chunk(sse('{"type": "message_start"}', "message_start"))
            delta: dict[str, Any] = {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "po"},
            }
            await conn.chunk(sse(json.dumps(delta), "content_block_delta"))
            await hold_back()
            delta["delta"]["text"] = "ng"
            await conn.chunk(sse(json.dumps(delta), "content_block_delta"))
            await conn.chunk(sse('{"type": "message_stop"}', "message_stop"))
            await conn.end()
            return
        if seen.path != "/v1/chat/completions":
            await conn.reply(404, {}, b"")
            return
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse(json.dumps({"choices": [{"delta": {"content": "po"}}]})))
        await hold_back()
        await conn.chunk(sse(json.dumps({"choices": [{"delta": {"content": "ng"}}]})))
        await conn.chunk(sse("[DONE]"))
        await conn.end()

    server_path = directory / "relay.sock"
    server = RelayServer(server_path, RelayApp(tokens.registry, RelayLimits()), tokens.registry)
    async with StandInProvider(handler) as provider:
        await server.start()
        try:
            yield server_path, provider, held
        finally:
            await server.stop()
            tokens.registry.close_all()


def _node(provider: StandInProvider) -> dict[str, Any]:
    providers = dict(PROVIDERS)
    providers["p1"] = replace(PROVIDERS["p1"], base_url=f"{provider.url}/v1")
    config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    return {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": config,
        "agent": freeze(_agent_of({**MAINTAINED, "user_prompt": "Say pong"}), config, providers),
    }


async def test_the_cli_of_the_job_gets_the_providers_stream_through_the_bridge_and_the_relay_and_the_job_never_sees_the_providers_key(
    relay: tuple[Path, StandInProvider, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: Any,
) -> None:
    path, provider, held = relay
    runner = JobScriptRunner(tmp_path, monkeypatch, capfd)
    held["ack_path"] = Path(f"{runner.log}.first")
    closed = Closed(monkeypatch)
    limits = Limits(
        runtime=runner,
        secrets=_resolve,
        external_agents_network_allowed=True,
        relay_socket=str(path),
    )
    view = RunView(RunContext({"vars": {"ticket": "t"}}), NodeIndex(), execution_id=EXECUTION)
    result = await _agent(_node(provider), limits, view)

    # the run is a pass and its answer is what the provider streamed, joined by the CLI
    assert result.outcome == "pass", (result.reason, result.detail)
    assert result.output == "pong"
    assert (result.data or {})["provider"] == {
        "id": "p1",
        "name": "LiteLLM",
        "interface": "openai_chat",
    }
    # the stream reached the CLI piece by piece: it had the first piece while the provider was still holding the second back
    assert held["first_seen_by_the_cli"] is True
    assert runner.seen("first") == "po" and runner.seen("status") == "200"

    # the provider got exactly one call, with ITS key (the relay's doing), the model of the run unchanged and the stream asked for
    [call] = provider.seen
    assert (call.method, call.path) == ("POST", "/v1/chat/completions")
    assert call.headers["authorization"] == f"Bearer {PROVIDER_KEY}"
    sent = json.loads(call.body)
    assert sent["model"] == MODEL and sent["stream"] is True
    # the list of models was answered by the relay itself: the provider was not asked, and the CLI saw the one model of its run
    assert json.loads(runner.seen("models"))["data"][0]["id"] == MODEL

    # the job: the token and nothing else of the model's credentials, in the environment of the job script and of the CLI only
    [job] = runner.jobs
    token = job.env["AGENT_MODEL_KEY"]
    assert token.startswith("oar_") and dict(job.env) == {"AGENT_MODEL_KEY": token}
    cli = json.loads(runner.seen("env"))
    assert cli["environment"]["OPENARTIFACT_GATEWAY_KEY"] == token
    assert cli["base"] == f"http://127.0.0.1:{adapter.RELAY_PORT}/v1"
    # the provider's key is in none of: the order, the program, the environment of the job, the environment and the arguments of the CLI, what the job printed
    outcome = json.dumps([result.output, result.data, result.detail, result.reason])
    places = [
        job.context_json,
        job.code,
        json.dumps(dict(job.env)),
        json.dumps(cli),
        outcome,
        (tmp_path / "order.json").read_text(),
        runner.seen("models"),
    ]
    assert not [place for place in places if PROVIDER_KEY in str(place)]
    # and the token, the credential the CLI did hold, is not what the provider was sent
    assert token not in json.dumps(
        [{"headers": s.headers, "body": s.body.decode()} for s in provider.seen]
    )

    # the node ended its token: the relay counted two requests (the list and the stream) and now refuses the token
    [counters] = closed.counters
    assert counters is not None and counters.requests == 2 and counters.bytes_out > 0
    # and the step shows exactly what the relay counted: the requests the CLI made through the bridge, and the bytes of the stream it was sent
    assert (result.detail or {})["relay"] == counters.as_detail()
    assert counters.refused == 0 and counters.bytes_in > 0
    assert len(tokens.registry) == 0
    async with httpx.AsyncClient(
        transport=httpx.AsyncHTTPTransport(uds=str(path)), base_url="http://relay"
    ) as client:
        again = await client.post(
            "/v1/chat/completions",
            json={"model": MODEL, "messages": []},
            headers={"authorization": f"Bearer {token}"},
        )
    assert again.status_code == 401 and len(provider.seen) == 1  # the provider was not asked again


async def test_a_run_whose_relay_is_gone_ends_with_the_job_scripts_own_sentence_and_the_provider_is_not_asked(
    relay: tuple[Path, StandInProvider, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: Any,
) -> None:
    """The socket file is there when the node starts (the engine checks it), but nothing listens: the job's own check of the socket ends the job before the CLI."""
    path, provider, held = relay
    runner = JobScriptRunner(tmp_path, monkeypatch, capfd)
    held["ack_path"] = Path(f"{runner.log}.first")
    path.unlink()  # a socket file nobody listens on, the way a relay that was killed leaves it
    with socket.socket(socket.AF_UNIX) as left:
        left.bind(str(path))
        limits = Limits(
            runtime=runner,
            secrets=_resolve,
            external_agents_network_allowed=True,
            relay_socket=str(path),
        )
        view = RunView(RunContext({"vars": {"ticket": "t"}}), NodeIndex(), execution_id=EXECUTION)
        result = await _agent(_node(provider), limits, view)
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason is not None and "The relay is not reachable" in result.reason
    assert provider.seen == [] and len(tokens.registry) == 0


# ── Claude Code (ADR-184, increment 5): the Messages interface, its headers and the model of the run for every request ─────────────────


def _claude_node(provider: StandInProvider) -> dict[str, Any]:
    """A Claude Code agent on a provider that offers the Messages interface at the stand-in's address (no ``/v1``) and takes its key as ``x-api-key``."""
    providers = dict(PROVIDERS)
    providers["p1"] = replace(
        PROVIDERS["p1"],
        interfaces={"anthropic_messages": {"base_url": provider.url, "key_header": "x-api-key"}},
    )
    config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    agent = _agent_of({**MAINTAINED, "runtime": "claude_code", "user_prompt": "Say pong"})
    return {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": config,
        "agent": freeze(agent, config, providers),
    }


def _limits(runner: JobScriptRunner, path: Path) -> Limits:
    return Limits(
        runtime=runner,
        secrets=_resolve,
        external_agents_network_allowed=True,
        relay_socket=str(path),
    )


async def test_claude_code_of_the_job_gets_the_providers_message_stream_through_the_bridge_and_the_relay_and_the_job_never_sees_the_providers_key(
    relay: tuple[Path, StandInProvider, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: Any,
) -> None:
    path, provider, held = relay
    runner = JobScriptRunner(tmp_path, monkeypatch, capfd, source=STAND_IN_CLAUDE)
    held["ack_path"] = Path(f"{runner.log}.first")
    closed = Closed(monkeypatch)
    view = RunView(RunContext({"vars": {"ticket": "t"}}), NodeIndex(), execution_id=EXECUTION)
    result = await _agent(_claude_node(provider), _limits(runner, path), view)

    # the run is a pass and its answer is what the provider streamed, joined by the CLI
    assert result.outcome == "pass", (result.reason, result.detail)
    assert result.output == "pong"
    assert (result.data or {})["provider"] == {
        "id": "p1",
        "name": "LiteLLM",
        "interface": "anthropic_messages",
    }
    # the stream reached the CLI piece by piece: it had the first piece while the provider was still holding the second back
    assert held["first_seen_by_the_cli"] is True
    assert runner.seen("first") == "po" and runner.seen("status") == "200"

    # the provider got three calls, each with ITS key in the header its record names and none with the token: the tokens to count, the stream, the background task
    paths = [(c.method, c.target) for c in provider.seen]
    assert paths == [
        ("POST", "/v1/messages/count_tokens"),
        ("POST", "/v1/messages?beta=true"),
        ("POST", "/v1/messages?beta=true"),
    ]
    for call in provider.seen:
        assert call.headers["x-api-key"] == PROVIDER_KEY and "authorization" not in call.headers
        assert call.headers["anthropic-version"] == "2023-06-01"
        assert call.headers["anthropic-beta"].startswith("claude-code-20250219")
        assert call.headers["x-claude-code-session-id"] == "6e940aed-a428-4eb3-bad0-acd1d3516230"
        assert "x-app" not in call.headers and not call.headers["user-agent"].startswith(
            "claude-cli"
        )
    streamed = json.loads(provider.seen[1].body)
    assert streamed["model"] == MODEL and streamed["stream"] is True
    # the model of the background task is the one the adapter put in ANTHROPIC_DEFAULT_HAIKU_MODEL: the relay let it through, because it is the model of the run
    assert json.loads(provider.seen[2].body)["model"] == MODEL
    assert runner.seen("background").startswith("200 ") and runner.seen("count").startswith("200 ")

    # the job: the token and nothing else of the model's credentials, in the environment of the job script and of the CLI only
    [job] = runner.jobs
    token = job.env["AGENT_MODEL_KEY"]
    assert token.startswith("oar_") and dict(job.env) == {"AGENT_MODEL_KEY": token}
    cli = json.loads(runner.seen("env"))
    assert cli["environment"]["ANTHROPIC_AUTH_TOKEN"] == token
    assert "ANTHROPIC_API_KEY" not in cli["environment"]
    assert cli["base"] == f"http://127.0.0.1:{adapter.RELAY_PORT}"
    assert cli["argv"][cli["argv"].index("--model") + 1] == MODEL
    # the provider's key is in none of: the order, the program, the environment of the job, the environment and the arguments of the CLI, what the job printed
    outcome = json.dumps([result.output, result.data, result.detail, result.reason])
    places = [
        job.context_json,
        job.code,
        json.dumps(dict(job.env)),
        json.dumps(cli),
        outcome,
        (tmp_path / "order.json").read_text(),
        runner.seen("count"),
        runner.seen("background"),
    ]
    assert not [place for place in places if PROVIDER_KEY in str(place)]
    # and the token, the credential the CLI did hold, is not what the provider was sent
    assert token not in json.dumps(
        [{"headers": s.headers, "body": s.body.decode()} for s in provider.seen]
    )

    # the node ended its token: the relay counted its three requests and now refuses the token, in the shape of the Messages API
    [counters] = closed.counters
    assert counters is not None and counters.requests == 3 and counters.bytes_out > 0
    assert (result.detail or {})["relay"] == counters.as_detail()
    assert counters.refused == 0 and counters.bytes_in > 0
    assert len(tokens.registry) == 0
    async with httpx.AsyncClient(
        transport=httpx.AsyncHTTPTransport(uds=str(path)), base_url="http://relay"
    ) as client:
        again = await client.post(
            "/v1/messages?beta=true",
            json={"model": MODEL, "messages": []},
            headers={"authorization": f"Bearer {token}"},
        )
    assert again.status_code == 401 and again.json()["type"] == "error"
    assert len(provider.seen) == 3  # the provider was not asked again


async def test_a_model_name_the_claude_code_of_the_job_made_up_is_refused_by_the_relay_in_words_that_name_both_and_the_provider_is_not_asked(
    relay: tuple[Path, StandInProvider, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: Any,
) -> None:
    """What the variables of the adapter prevent: a subagent that asked for ``claude-haiku-5-5`` (Claude Code 2.1.346, 2026-12-14). Here the CLI is told to do so
    again, and the whole way refuses it: the bridge carries it, the relay answers 400 and the provider never hears of it."""
    path, provider, held = relay
    runner = JobScriptRunner(
        tmp_path,
        monkeypatch,
        capfd,
        source=STAND_IN_CLAUDE,
        environment={"ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-haiku-5-5"},
    )
    held["ack_path"] = Path(f"{runner.log}.first")
    view = RunView(RunContext({"vars": {"ticket": "t"}}), NodeIndex(), execution_id=EXECUTION)
    result = await _agent(_claude_node(provider), _limits(runner, path), view)
    background = runner.seen("background")
    assert background.startswith("400 ")
    assert json.loads(background[4:])["error"]["message"] == (
        f'The model "claude-haiku-5-5" is not the model of this run ("{MODEL}")'
    )
    assert [c.target for c in provider.seen] == [
        "/v1/messages/count_tokens",
        "/v1/messages?beta=true",
    ]  # the two calls of the run's own model, not the third
    # the step shows the refusal: three requests let in, one of them refused because of its model name
    assert (result.detail or {})["relay"]["requests"] == 3
    assert (result.detail or {})["relay"]["refused"] == 1
    assert (
        result.outcome == "fail"
    )  # the stand-in CLI says so in its result, as Claude Code would for a request that failed
