"""The listener of the relay: a second small uvicorn server on a Unix socket, inside the application's own process and event loop
(ADR-184, section 5.4; ADR-094: one process).

It is started with the application and only when ``OPENARTIFACT_RELAY_SOCKET`` is set, and stopped with it. Four things make it safe to
run beside the main server:

- The socket is made here, not by uvicorn: a stale file of an earlier start is replaced (and only a socket nobody listens on; a file that
  is none, or a socket that answers, is refused), its mode lets any user connect (the user of a job is random), and a failure to make it
  is an error the caller can handle, not a ``sys.exit`` inside a task.
- uvicorn is given the open socket and the relay's application; it has no lifespan, no access log of its own (the relay writes its one
  line), no proxy headers and no websockets.
- ``capture_signals`` is switched off. Every ``uvicorn.Server.serve`` takes over SIGINT and SIGTERM for the time it runs and puts the
  old handlers back after it; a second server in the same process would take them from the main one, which would then never be told to
  stop. Tried: with the default, the handlers of the main server are replaced while the relay runs; with this subclass they are not.
- A stop first ends every token (the requests on their way are cancelled and drop their connections), then the server, then removes the
  socket file.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import stat
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from openartifact.config import Settings
from openartifact.relay import tokens as owner
from openartifact.relay.app import OnRefused, RelayApp
from openartifact.relay.limits import RelayLimits
from openartifact.relay.tokens import RelayTokens

logger = logging.getLogger("openartifact.relay")

#: Seconds the server may take to end its connections when it stops (the tokens are already ended, so they close at once).
GRACEFUL_SECONDS = 3
#: Seconds to wait for the server to come up or to go down.
START_SECONDS = 10.0
STOP_SECONDS = 10.0


class RelayStartError(Exception):
    """The relay's socket could not be made; the message says why and names the setting."""


class _QuietProtocol(H11Protocol):
    """uvicorn's HTTP/1.1 protocol with two changes.

    Its access line is off: the relay writes one line of its own for each request.

    A request has to arrive in time. uvicorn times a connection out only after an answer, and any byte of data cancels that timer, so
    a connection that sends nothing, or sends its headers one byte at a time, would stay open for ever (a job could use up the file
    descriptors of the application that way). Here a timer of ``timeout_keep_alive`` seconds runs from the moment a connection is made,
    and again after each answer, and is cancelled only when the headers of a request are complete (a new request cycle exists), not by
    the bytes that come before.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.access_log = False
        self._header_timer: asyncio.TimerHandle | None = None
        self._cycle_at_arming: object = None

    def _arm(self) -> None:
        self._disarm()
        self._cycle_at_arming = self.cycle
        self._header_timer = self.loop.call_later(self.timeout_keep_alive, self._header_timeout)

    def _disarm(self) -> None:
        if self._header_timer is not None:
            self._header_timer.cancel()
            self._header_timer = None

    def _header_timeout(self) -> None:
        self._header_timer = None
        if not self.transport.is_closing():
            self.transport.close()

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        self._arm()

    def connection_lost(self, exc: Exception | None) -> None:
        self._disarm()
        super().connection_lost(exc)

    def data_received(self, data: bytes) -> None:
        super().data_received(data)
        if self.cycle is not self._cycle_at_arming:  # the headers of a request are complete
            self._disarm()

    def on_response_complete(self) -> None:
        super().on_response_complete()
        if not self.transport.is_closing():
            self._arm()


class _InLoopServer(uvicorn.Server):
    """A server that lives inside a running loop and leaves the process's signals to the main server."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None, None, None]:
        yield


def _make_socket(path: Path) -> socket.socket:
    """A listening socket at ``path``, connectable by any user. Raises :class:`RelayStartError`."""
    setting = "OPENARTIFACT_RELAY_SOCKET"
    if not path.parent.is_dir():
        raise RelayStartError(f"{setting}: the directory {path.parent} does not exist")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        mode = 0
    except OSError as error:
        raise RelayStartError(f"{setting}: {path} cannot be read ({error.strerror})") from error
    if mode:
        if not stat.S_ISSOCK(mode):
            raise RelayStartError(f"{setting}: {path} exists and is not a socket")
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(str(path))
        except OSError:  # nobody listens: the file is left over from an earlier start
            os.unlink(path)
        else:
            raise RelayStartError(f"{setting}: {path} is already served by another process")
        finally:
            probe.close()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(str(path))
        os.chmod(path, 0o666)
        sock.listen(128)
        sock.setblocking(False)
    except OSError as error:
        sock.close()
        raise RelayStartError(f"{setting}: {path} cannot be made ({error.strerror})") from error
    return sock


class RelayServer:
    """The relay on its socket: :meth:`start` and :meth:`stop` (``async``, in the loop of the application)."""

    def __init__(
        self, path: Path, app: RelayApp, tokens: RelayTokens, *, keep_alive_seconds: int = 5
    ) -> None:
        self.path = path
        self._keep_alive = keep_alive_seconds
        self._app = app
        self._tokens = tokens
        self._server: _InLoopServer | None = None
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """Make the socket and serve on it; returns when it accepts connections. Raises :class:`RelayStartError`."""
        if self._server is not None:
            raise RuntimeError("The relay is already started")
        sock = _make_socket(self.path)
        config = uvicorn.Config(
            self._app,
            log_config=None,  # the application's own logging stays as it is: this must not configure uvicorn's loggers again
            lifespan="off",
            http=_QuietProtocol,
            ws="none",
            interface="asgi3",
            proxy_headers=False,
            server_header=False,
            timeout_keep_alive=self._keep_alive,
            timeout_graceful_shutdown=GRACEFUL_SECONDS,
        )
        server = _InLoopServer(config)

        async def serve() -> None:
            try:
                await server.serve(sockets=[sock])
            except SystemExit:  # uvicorn exits that way when it cannot start; inside a task that would stop the whole loop
                logger.error("The relay's server could not start")

        task = asyncio.create_task(serve(), name="relay-server")
        try:
            async with asyncio.timeout(START_SECONDS):
                while not server.started and not task.done():
                    await asyncio.sleep(0.01)
        except TimeoutError:
            server.should_exit = True
            task.cancel()
        if not server.started:
            if task.done() and not task.cancelled() and task.exception() is not None:
                logger.error("The relay's server failed to start", exc_info=task.exception())
            sock.close()
            with contextlib.suppress(OSError):
                os.unlink(self.path)
            raise RelayStartError(
                f"OPENARTIFACT_RELAY_SOCKET: the server on {self.path} did not start"
            )
        self._server, self._task = server, task
        logger.info("The relay listens on %s", self.path)

    async def stop(self) -> None:
        """End every token, stop the server and remove the socket file. Stopping a relay that is not started does nothing."""
        server, task = self._server, self._task
        if server is None or task is None:
            return
        self._server = self._task = None
        self._tokens.close_all()  # the requests on their way are cancelled and their connections drop
        server.should_exit = True
        try:
            await asyncio.wait_for(asyncio.shield(task), STOP_SECONDS)
        except TimeoutError:
            server.force_exit = True
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        with contextlib.suppress(OSError):
            os.unlink(self.path)
        logger.info("The relay stopped")


@asynccontextmanager
async def relay_listening(
    settings: Settings,
    *,
    tokens: RelayTokens = owner.registry,
    on_refused: OnRefused | None = None,
) -> AsyncIterator[RelayServer | None]:
    """The relay for the time of the block, when ``settings.relay_socket`` is set; otherwise nothing (``None``) and nothing is listened on.

    A socket that cannot be made does not stop the application: the error is logged with the setting's name, and a run that needs the
    relay fails at its start with "The relay is not available" (ADR-184, section 7); an own connection is unaffected."""
    if not settings.relay_socket:
        yield None
        return
    app = RelayApp(tokens, RelayLimits.from_settings(settings), on_refused=on_refused)
    server = RelayServer(Path(settings.relay_socket), app, tokens)
    try:
        await server.start()
    except RelayStartError as error:
        logger.error("The relay is not available: %s", error)
        yield None
        return
    try:
        yield server
    finally:
        await server.stop()
