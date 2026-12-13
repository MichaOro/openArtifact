"""The job script of an external agent and the way to the relay (ADR-184, section 5.4, increment 3): the bridge on 127.0.0.1 and the order's ``relay`` block.

The bridge is a byte pipe between the job's loopback and a Unix socket, so it is tested against a stand-in of that socket (a small server in a temporary
directory; the relay itself is another increment): one echo, a stream that arrives in pieces while it is still open, the half-close in both directions, many
connections at once, a socket that is not there, and the end of the thread. The job script is run for real with a stand-in CLI that talks through the bridge.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import adapter, job_script
from openartifact.runtime import protocol
from tests.external_support import GitServer
from tests.test_external_job_script import (
    Calls,
    _fake,
    _git,
    _order,
    _run,
    calls,
    server,
)

__all__ = ["calls", "server"]  # the fixtures of the tests of the job script, used by name

WAIT = 10.0  # the most a test waits for the other side: a bridge that holds back what it was given fails by this, not by hanging


@pytest.fixture(autouse=True)
def _a_closed_connection_is_an_error_and_not_a_signal() -> Iterator[None]:
    """Python ignores SIGPIPE, so that a write to a connection the other side closed is an error the code handles (the job script is a program of its own and has
    this). A test that ran the job's entry in this process (``tests/test_runtime_flow.py``: the entry gives the code the default signals) leaves the default behind,
    and then the first reset connection of a test here would end the whole test run with the signal (exit status 141)."""
    before = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    yield
    signal.signal(signal.SIGPIPE, before)


@pytest.fixture
def directory() -> Iterator[Path]:
    """A directory with a short path: a Unix socket path has at most 107 bytes (a pytest directory may be longer)."""
    path = Path(tempfile.mkdtemp(prefix="oa-rb-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


class Standin:
    """A stand-in of the relay's socket: every connection is handed to ``handler`` in a thread of its own."""

    def __init__(self, path: Path, handler: Callable[[socket.socket], None]) -> None:
        self.path = str(path)
        self.handler = handler
        self.accepted = 0
        self._stopped = threading.Event()
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.path)
        self._server.listen(64)
        self._server.settimeout(0.1)
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self) -> None:
        while not self._stopped.is_set():
            try:
                connection, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.accepted += 1
            threading.Thread(target=self._handle, args=(connection,), daemon=True).start()

    def _handle(self, connection: socket.socket) -> None:
        connection.settimeout(WAIT)
        with connection, contextlib.suppress(OSError):
            self.handler(connection)

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join(5)
        self._server.close()
        Path(self.path).unlink(missing_ok=True)


def echo(connection: socket.socket) -> None:
    while data := connection.recv(65536):
        connection.sendall(data)


@pytest.fixture
def standin(directory: Path) -> Iterator[Callable[[Callable[[socket.socket], None]], Standin]]:
    made: list[Standin] = []

    def make(handler: Callable[[socket.socket], None] = echo) -> Standin:
        found = Standin(directory / f"relay{len(made)}.sock", handler)
        made.append(found)
        return found

    yield make
    for each in made:
        each.stop()


@pytest.fixture
def bridge_to() -> Iterator[Callable[[str], job_script.RelayBridge]]:
    """A started bridge on a port the system chose, to the socket at the given path; ended after the test."""
    made: list[job_script.RelayBridge] = []

    def make(path: str) -> job_script.RelayBridge:
        found = job_script.RelayBridge(0, path)
        found.start()
        made.append(found)
        return found

    yield make
    for each in made:
        each.stop()


def connect(bridge: job_script.RelayBridge) -> socket.socket:
    found = socket.create_connection((job_script.RELAY_HOST, bridge.port), timeout=WAIT)
    return found


def is_closed_without_an_answer(connection: socket.socket) -> bool:
    """The other side closed the connection and sent nothing: the stream ends, or it is reset (a side that closes with a request it has not read resets it)."""
    try:
        return read_all(connection) == b""
    except ConnectionResetError:
        return True


def read_all(connection: socket.socket) -> bytes:
    """Everything up to the end of the stream (the other side's ``FIN``)."""
    data = b""
    while chunk := connection.recv(65536):
        data += chunk
    return data


# ── what the bridge does with bytes ──────────────────────────────────


def test_a_request_goes_to_the_socket_and_the_answer_comes_back(
    standin: Any, bridge_to: Any
) -> None:
    relay = standin()
    bridge = bridge_to(relay.path)
    assert bridge.host == "127.0.0.1"  # the job's own loopback: nothing outside the job reaches it
    with connect(bridge) as client:
        client.sendall(b"POST /v1/chat/completions\r\n\r\n{}")
        assert client.recv(65536) == b"POST /v1/chat/completions\r\n\r\n{}"
    assert relay.accepted == 1 and bridge.connections == 1 and bridge.failed == 0


def test_a_connection_to_the_bridge_is_a_new_connection_to_the_socket(
    standin: Any, bridge_to: Any
) -> None:
    relay = standin()
    bridge = bridge_to(relay.path)
    for round_ in range(3):  # a client that reconnects (a keep-alive that ended) is served again
        with connect(bridge) as client:
            client.sendall(f"round {round_}".encode())
            assert client.recv(65536) == f"round {round_}".encode()
    assert relay.accepted == 3 and bridge.connections == 3


def test_a_streamed_answer_arrives_piece_by_piece_while_the_stream_is_still_open(
    standin: Any, bridge_to: Any
) -> None:
    """The socket sends the second piece only after the client says it has the first: a bridge that held bytes back until a message, a buffer or the end of the stream
    was complete would leave the client without the first piece, and the test would end by its time limit instead of by a wrong answer."""
    seen: dict[str, bytes] = {}

    def stream(connection: socket.socket) -> None:
        connection.recv(65536)  # the request
        connection.sendall(b"data: one\n\n")
        seen["ack"] = connection.recv(65536)  # the client has the first piece
        connection.sendall(b"data: two\n\n")
        connection.sendall(b"data: [DONE]\n\n")

    bridge = bridge_to(standin(stream).path)
    with connect(bridge) as client:
        client.sendall(b"request")
        assert (
            client.recv(65536) == b"data: one\n\n"
        )  # while the socket still has two pieces to send
        client.sendall(b"got one")
        assert read_all(client) == b"data: two\n\ndata: [DONE]\n\n"
    assert seen["ack"] == b"got one"


def test_a_request_of_many_megabytes_arrives_whole_and_in_order(
    standin: Any, bridge_to: Any
) -> None:
    """A request body of the CLI (a long conversation) is far larger than any buffer on the way; the socket answers with the size and a hash of what it read."""
    import hashlib

    def measure(connection: socket.socket) -> None:
        digest, size = hashlib.sha256(), 0
        while data := connection.recv(65536):
            digest.update(data)
            size += len(data)
        connection.sendall(f"{size} {digest.hexdigest()}".encode())

    payload = bytes(range(256)) * (16 * 1024)  # 4 MiB
    bridge = bridge_to(standin(measure).path)
    with connect(bridge) as client:
        client.sendall(payload)
        client.shutdown(socket.SHUT_WR)
        assert read_all(client).decode() == f"{len(payload)} {hashlib.sha256(payload).hexdigest()}"


def test_the_half_close_of_the_client_reaches_the_socket_and_the_answer_still_comes_back(
    standin: Any, bridge_to: Any
) -> None:
    def count(connection: socket.socket) -> None:
        total = len(read_all(connection))  # it answers only when the client's side has ended
        connection.sendall(f"read {total}".encode())

    bridge = bridge_to(standin(count).path)
    with connect(bridge) as client:
        client.sendall(b"x" * 1000)
        client.shutdown(socket.SHUT_WR)
        assert read_all(client) == b"read 1000"


def test_the_half_close_of_the_socket_reaches_the_client_and_the_client_can_still_send(
    standin: Any, bridge_to: Any
) -> None:
    late: dict[str, bytes] = {}
    ended = threading.Event()

    def say_bye_then_listen(connection: socket.socket) -> None:
        connection.sendall(b"bye")
        connection.shutdown(socket.SHUT_WR)  # this side is done; the other may go on
        late["data"] = read_all(connection)
        ended.set()

    bridge = bridge_to(standin(say_bye_then_listen).path)
    with connect(bridge) as client:
        assert read_all(client) == b"bye"  # the end of the socket's stream, passed on
        client.sendall(b"late words")
        client.shutdown(socket.SHUT_WR)
        assert ended.wait(WAIT), "the socket never saw the end of the client's stream"
    assert late["data"] == b"late words"


def test_twenty_connections_are_served_at_once_and_each_gets_its_own_bytes_back(
    standin: Any, bridge_to: Any
) -> None:
    """Every connection waits for the other nineteen to be open before it answers, so a bridge that served them one after the other would never answer."""
    everyone = threading.Barrier(20, timeout=WAIT)

    def echo_when_everyone_is_there(connection: socket.socket) -> None:
        first = connection.recv(65536)
        everyone.wait()
        connection.sendall(first)
        echo(connection)

    relay = standin(echo_when_everyone_is_there)
    bridge = bridge_to(relay.path)

    def exchange(number: int) -> bytes:
        payload = f"client {number:02d} ".encode() * 5000  # 60 kB each, different for each
        with connect(bridge) as client:
            sender = threading.Thread(target=lambda: client.sendall(payload))
            sender.start()
            got = b""
            while len(got) < len(payload):
                chunk = client.recv(65536)
                assert chunk, f"client {number}: the connection ended after {len(got)} bytes"
                got += chunk
            sender.join(WAIT)
        assert got == payload, f"client {number} got the bytes of another"
        return got

    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(exchange, range(20)))
    assert len({*results}) == 20
    assert relay.accepted == bridge.connections == 20 and bridge.failed == 0


# ── a socket that cannot be reached ──────────────────────────────────


def test_a_socket_that_is_not_there_closes_the_clients_connection_and_is_counted_and_said_once(
    directory: Path, bridge_to: Any, capfd: pytest.CaptureFixture[str]
) -> None:
    path = str(directory / "not-there.sock")
    bridge = bridge_to(path)
    for _ in range(2):
        with connect(bridge) as client:
            client.sendall(b"hello")
            assert is_closed_without_an_answer(
                client
            )  # the connection is closed: all a byte pipe can say
    assert (bridge.connections, bridge.failed) == (2, 2)
    assert bridge.problem is not None
    assert path in bridge.problem and "FileNotFoundError" in bridge.problem
    said = capfd.readouterr().err.splitlines()
    assert said == [f"relay bridge: {bridge.problem}"]  # once, not once for each connection


def test_the_bridge_goes_on_when_the_socket_comes_back_and_the_connection_that_failed_stays_counted(
    directory: Path, standin: Any, bridge_to: Any
) -> None:
    path = directory / "later.sock"
    bridge = bridge_to(str(path))
    with connect(bridge) as client:
        assert is_closed_without_an_answer(client)
    assert bridge.failed == 1
    relay = Standin(path, echo)  # the relay is there now
    try:
        with connect(bridge) as client:
            client.sendall(b"back")
            assert client.recv(65536) == b"back"
    finally:
        relay.stop()
    assert (bridge.connections, bridge.failed) == (2, 1)


def test_a_connection_that_breaks_in_the_middle_ends_only_itself(
    standin: Any, bridge_to: Any
) -> None:
    served: list[int] = []

    def break_off_the_first(connection: socket.socket) -> None:
        served.append(1)
        if len(served) > 1:
            echo(connection)
            return
        connection.recv(65536)
        connection.sendall(b"half an answ")
        connection.close()  # the whole socket, not a half-close

    bridge = bridge_to(standin(break_off_the_first).path)
    with connect(bridge) as client:
        client.sendall(b"request")
        assert read_all(client) == b"half an answ"
    with connect(bridge) as client:  # the bridge is as it was: the next connection is served
        client.sendall(b"fine")
        assert client.recv(65536) == b"fine"
    assert bridge.failed == 0  # a connection that ended is not a socket that cannot be reached


# ── the end of the bridge ────────────────────────────────────────────


def _bridge_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "relay-bridge"]


def test_stopping_the_bridge_ends_its_thread_frees_the_port_and_closes_the_connections_that_are_open(
    standin: Any,
) -> None:
    relay = standin()
    bridge = job_script.RelayBridge(0, relay.path)
    bridge.start()
    port = bridge.port
    assert bridge.alive() and len(_bridge_threads()) == 1
    client = connect(bridge)
    client.sendall(b"still open")
    assert client.recv(65536) == b"still open"
    bridge.stop()
    assert not bridge.alive() and _bridge_threads() == []
    assert read_all(client) == b""  # the open connection was closed with the bridge
    client.close()
    with pytest.raises(ConnectionRefusedError):  # nothing listens on the port any more
        socket.create_connection((job_script.RELAY_HOST, port), timeout=WAIT).close()
    bridge.stop()  # a second stop is harmless


def test_the_port_taken_by_another_listener_is_an_error_of_the_start_not_a_thread_that_dies_unseen() -> (
    None
):
    with socket.socket() as taken:
        taken.bind((job_script.RELAY_HOST, 0))
        taken.listen(1)
        bridge = job_script.RelayBridge(taken.getsockname()[1], "/nowhere.sock")
        with pytest.raises(OSError):
            bridge.start()
    assert not bridge.alive()


def test_the_thread_is_a_daemon_so_a_job_that_ends_without_stopping_it_ends(
    directory: Path,
) -> None:
    """A program whose last statement leaves the bridge running would wait for it for ever if its thread were not a daemon."""
    program = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('job_script', {job_script.__file__!r})\n"
        "module = importlib.util.module_from_spec(spec); sys.modules['job_script'] = module; spec.loader.exec_module(module)\n"
        f"bridge = module.RelayBridge(0, {str(directory / 'x.sock')!r}); bridge.start()\n"
        "print('listening', bridge.port, flush=True)\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", program], capture_output=True, text=True, timeout=WAIT
    )
    assert done.returncode == 0 and done.stdout.startswith("listening "), done.stderr


# ── the job script with a relay block ────────────────────────────────

#: A CLI that talks through the bridge the way a CLI would: a connection to the address in its environment, a request, the answer.
CLI_THROUGH_THE_BRIDGE = """#!{python}
import json, os, socket
log = os.environ["FAKE_LOG"]
with open(log + ".env", "w") as handle:
    json.dump(dict(os.environ), handle)
sent = open("/dev/stdin").read()
connection = socket.create_connection(("127.0.0.1", int(os.environ["FAKE_RELAY_PORT"])), timeout=10)
connection.sendall(b"request of the cli")
connection.shutdown(socket.SHUT_WR)
answer = b""
while chunk := connection.recv(65536):
    answer += chunk
open(log + ".answer", "wb").write(answer)
print(json.dumps({{"type": "result", "is_error": False, "result": answer.decode()}}))
"""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _with_relay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    directory: Path,
    path: str,
    *,
    git: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], int]:
    """An order that has the relay block, in a tree where the relay's directory is the temporary one, and a CLI that goes through the bridge."""
    monkeypatch.setattr(job_script, "RELAY_MOUNT", str(directory))
    port = _free_port()
    order = _order(tmp_path, git=git, env={"FAKE_RELAY_PORT": str(port)})
    cli = tmp_path / "claude"
    cli.write_text(CLI_THROUGH_THE_BRIDGE.format(python=sys.executable))
    cli.chmod(0o755)
    order["cli"]["argv"] = [str(cli)]
    order["relay"] = {"port": port, "socket": path}
    return order, port


def _steps(out: str) -> list[dict[str, Any]]:
    return [json.loads(x[len("OA-STEP ") :]) for x in out.splitlines() if x.startswith("OA-STEP ")]


def test_the_cli_of_a_job_with_a_relay_block_reaches_the_socket_through_the_bridge_that_ends_with_the_job(
    tmp_path: Path,
    directory: Path,
    standin: Any,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    def answer(connection: socket.socket) -> None:
        asked = read_all(connection)
        connection.sendall(b"the relay answers: " + asked)

    relay = standin(answer)
    order, port = _with_relay(tmp_path, monkeypatch, directory, relay.path)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1")
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    # the CLI was started after the bridge was up, and what it sent came back from the socket
    assert (tmp_path / "fake.answer").read_bytes() == b"the relay answers: request of the cli"
    relayed = next(step for step in _steps(out) if step["step"] == "relay")
    assert (relayed["ok"], relayed["connections"], relayed["failed"]) == (True, 1, 0)
    # the bridge ended with the job: no thread, nobody on the port
    assert _bridge_threads() == []
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", port), timeout=WAIT).close()
    # nothing of the bridge is in the CLI's environment but the address the order gave it; the proxy leaves 127.0.0.1 alone
    seen = json.loads(_fake(tmp_path, "env"))
    assert seen["NO_PROXY"].split(",") == ["localhost", "127.0.0.1", "::1"]
    assert "127.0.0.1" in seen["NO_PROXY"].split(",")
    assert not [name for name in seen if "RELAY" in name.upper() and name != "FAKE_RELAY_PORT"]


@pytest.mark.parametrize(
    ("how", "said"),
    [
        ("missing", "there is no socket at"),
        ("stale", "nothing listens on the socket"),
    ],
)
def test_a_relay_that_cannot_be_reached_ends_the_job_before_the_clone_and_the_cli_with_a_sentence(
    tmp_path: Path,
    directory: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    how: str,
    said: str,
) -> None:
    path = str(directory / "relay.sock")
    if how == "stale":  # a socket file nobody listens on: what a relay that was killed leaves
        with socket.socket(socket.AF_UNIX) as left:
            left.bind(path)
    order, _ = _with_relay(tmp_path, monkeypatch, directory, path, git=_git(server))
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_RELAY, out
    failed = [step for step in _steps(out) if step.get("ok") is False]
    assert len(failed) == 1 and failed[0]["step"] == "relay"
    assert (
        failed[0]["error"].startswith("The relay is not reachable: ") and said in failed[0]["error"]
    )
    assert path in failed[0]["error"]
    # nothing was cloned and the CLI was never started, and no bridge was left
    assert server.requests == [] and calls.cli == []
    assert not (tmp_path / "fake.argv").exists() and not (tmp_path / "fake.answer").exists()
    assert _bridge_threads() == []
    assert '"step":"start"' in out  # the order itself was fine: it is the relay that was missing


def test_a_job_without_a_relay_block_starts_no_bridge_and_says_nothing_of_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    started: list[Any] = []
    monkeypatch.setattr(job_script, "RelayBridge", lambda *a, **k: started.append(a))
    code, out = _run(tmp_path, _order(tmp_path, git=None), monkeypatch, capfd)
    assert code == 0 and started == []
    assert "relay" not in out and _bridge_threads() == []


def test_a_port_that_is_taken_ends_the_job_before_the_cli_with_a_sentence(
    tmp_path: Path,
    directory: Path,
    standin: Any,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    relay = standin()
    order, port = _with_relay(tmp_path, monkeypatch, directory, relay.path)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", port))
        taken.listen(1)
        code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_RELAY
    failed = [step for step in _steps(out) if step.get("ok") is False]
    assert len(failed) == 1 and f"cannot listen on 127.0.0.1:{port}" in failed[0]["error"]
    assert not (tmp_path / "fake.argv").exists()


# ── the order's relay block is checked ───────────────────────────────

GOOD = {"port": 18484, "socket": "/relay/relay.sock"}
NOT_USABLE = "The order's relay part is not usable"
PORT = "The relay's port is not one a job may listen on (1024 to 65535)"
SOCKET = "The relay's socket is not a file of the directory /relay"


def _check(relay: Any) -> None:
    job_script.check_order({"version": 1, "cli": {"argv": ["x"]}, "relay": relay})


def test_a_relay_block_of_a_port_and_a_file_of_the_relays_directory_is_accepted() -> None:
    for relay in (
        GOOD,
        {"port": 1024, "socket": "/relay/a"},
        {"port": 65535, "socket": "/relay/r.1-x_y.sock"},
    ):
        _check(relay)
    _check(None)  # no block: no relay
    assert job_script.check_order({"version": 1, "cli": {"argv": ["x"]}})["cli"]["argv"] == [
        "x"
    ]  # and the key may be missing altogether


@pytest.mark.parametrize(
    ("relay", "said"),
    [
        ("yes", NOT_USABLE),
        ([], NOT_USABLE),
        ({}, NOT_USABLE),
        ({"port": 18484}, NOT_USABLE),
        ({"socket": "/relay/relay.sock"}, NOT_USABLE),
        # an order that carries more than the two things is refused: no token and no address of the model server travel in this block
        ({**GOOD, "token": "oar_abc"}, NOT_USABLE),
        ({**GOOD, "host": "10.0.0.1"}, NOT_USABLE),
        ({**GOOD, "port": 80}, PORT),  # a job's user may not listen below 1024
        ({**GOOD, "port": 0}, PORT),
        ({**GOOD, "port": 65536}, PORT),
        ({**GOOD, "port": -1}, PORT),
        ({**GOOD, "port": "18484"}, PORT),
        ({**GOOD, "port": 18484.0}, PORT),
        ({**GOOD, "port": True}, PORT),  # a boolean is an int in Python, and not a port
        ({**GOOD, "port": None}, PORT),
        ({**GOOD, "socket": "/etc/passwd"}, SOCKET),
        ({**GOOD, "socket": "/tools/relay.sock"}, SOCKET),
        ({**GOOD, "socket": "/relay"}, SOCKET),
        ({**GOOD, "socket": "/relay/"}, SOCKET),
        ({**GOOD, "socket": "/relay/../etc/relay.sock"}, SOCKET),
        (
            {**GOOD, "socket": "/relay/sub/relay.sock"},
            SOCKET,
        ),  # a file of the directory, not of a directory below
        ({**GOOD, "socket": "/relay/.relay.sock"}, SOCKET),
        ({**GOOD, "socket": "/relay/..sock"}, SOCKET),
        ({**GOOD, "socket": "/relayx/relay.sock"}, SOCKET),
        ({**GOOD, "socket": "relay.sock"}, SOCKET),
        ({**GOOD, "socket": "/relay/a b"}, SOCKET),
        ({**GOOD, "socket": "/relay/" + "x" * 65}, SOCKET),
        ({**GOOD, "socket": 5}, SOCKET),
        ({**GOOD, "socket": None}, SOCKET),
    ],
)
def test_a_relay_block_that_is_not_a_port_and_a_file_of_the_relays_directory_is_refused_with_its_reason(
    relay: Any, said: str
) -> None:
    with pytest.raises(job_script.StopError) as refused:
        _check(relay)
    assert (refused.value.code, refused.value.step, refused.value.message) == (
        job_script.EXIT_ORDER,
        "order",
        said,
    )


def test_an_order_with_a_bad_relay_block_is_refused_before_anything_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    order = _order(tmp_path, git=None)
    order["relay"] = {**GOOD, "socket": "/etc/passwd"}
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_ORDER and SOCKET in out
    assert '"step":"start"' not in out and not (tmp_path / "fake.argv").exists()


# ── the three places that name the same things ───────────────────────


def test_the_job_script_the_runner_and_the_adapters_name_the_same_mount_the_same_socket_and_the_same_port() -> (
    None
):
    from openartifact.runtime import runner

    assert job_script.RELAY_MOUNT == protocol.RELAY_MOUNT == "/relay"
    # the adapter's socket is a file of that directory, and the block it writes is one the script accepts
    assert f"{protocol.RELAY_MOUNT}/relay.sock" == adapter.RELAY_SOCKET
    block = adapter.relay_order()
    assert block == {"port": adapter.RELAY_PORT, "socket": adapter.RELAY_SOCKET}
    job_script.check_relay(block)
    # the runner binds the volume at the very place the script looks
    definition = runner.container_definition(
        runner.RunnerSettings(
            _env_file=None,  # type: ignore[call-arg]
            image="i",
            agent_image="a",
            tools_volume="t",
            relay_volume="r",
        ),
        "a" * 32,
        protocol.JobLimits(
            timeout_seconds=60,
            memory_mb=2048,
            processes=256,
            cpus=1,
            file_mb=64,
            open_files=256,
            output_bytes=1024,
        ),
        200_001,
        None,
        None,
        1,
        kind="agent",
        relay=True,
    )
    assert f"r:{job_script.RELAY_MOUNT}:ro" in definition["HostConfig"]["Binds"]
    assert (
        1024 <= adapter.RELAY_PORT < 32768
    )  # not in the range Linux gives to outgoing connections
    assert job_script.RELAY_HOST == "127.0.0.1"


def test_the_proxy_the_runner_gives_a_job_leaves_the_bridges_address_alone() -> None:
    """With the egress proxy a job's CLI is told to send everything to the proxy except what NO_PROXY names; the bridge is on 127.0.0.1."""
    from openartifact.runtime import runner

    names = runner.NO_PROXY.split(",")
    assert "127.0.0.1" in names and job_script.RELAY_HOST in names
    settings = runner.RunnerSettings(
        _env_file=None,  # type: ignore[call-arg]
        image="i",
        agent_image="a",
        tools_volume="t",
        relay_volume="r",
        agent_proxy="http://egress-proxy:3128",
    )
    limits = protocol.JobLimits(
        timeout_seconds=60,
        memory_mb=2048,
        processes=256,
        cpus=1,
        file_mb=64,
        open_files=256,
        output_bytes=1024,
    )
    found = runner.container_definition(
        settings, "a" * 32, limits, 200_001, "agents-net", None, 1, kind="agent", relay=True
    )
    assert "NO_PROXY=localhost,127.0.0.1,::1" in found["Env"]
    assert "no_proxy=localhost,127.0.0.1,::1" in found["Env"]
    assert (
        found["HostConfig"]["Binds"][-1] == "r:/relay:ro"
    )  # the relay and the proxy are not alternatives
