"""The runner (ADR-113): the one service that may start containers; every job is a container of its own.

Start: ``python -m openartifact.runtime.runner`` with the ``OPENARTIFACT_RUNNER_*`` environment (:class:`RunnerSettings`). It
listens on a Unix socket that only the application can reach and talks to the Docker daemon over its socket.

For each connection: one :class:`~openartifact.runtime.protocol.JobRequest` line in, one
:class:`~openartifact.runtime.protocol.JobOutcome` line out. The request only *asks*; :func:`container_definition` builds the
container from constants and the request's values lowered to this runner's ceilings, with the workspace looked up in the
operator's list. Nothing of a request becomes an image, a path, a mount or an option of its own. The job's secrets and context
go to the container's stdin, never into its definition, and Docker keeps no log of the job.

The job lives as long as the connection: when the application closes it (stopped run, timeout, crash), the container is
removed at once. At the start, and every :data:`SWEEP_SECONDS`, every container of this runner's scope that is past its
deadline (or left from a runner before this one) is removed too.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import os
import secrets
import signal
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from openartifact.runtime import installer
from openartifact.runtime.docker_api import DockerClient, DockerError
from openartifact.runtime.policy import PROFILES
from openartifact.runtime.protocol import (
    ENV_NAME,
    MAX_REQUEST_BYTES,
    RELAY_MOUNT,
    RESULT_MAX_BYTES,
    TAIL_BYTES,
    WORKSPACE_NAME,
    JobKind,
    JobLimits,
    JobOutcome,
    JobRequest,
    StreamOutput,
    refusal,
)

logger = logging.getLogger("openartifact.runner")

LABEL_SCOPE = "org.openartifact.runtime.scope"
LABEL_JOB = "org.openartifact.runtime.job"
LABEL_DEADLINE = "org.openartifact.runtime.deadline"
SWEEP_SECONDS = 30.0
#: A container may live this long beyond its job's timeout before a sweep removes it (start, output, removal).
DEADLINE_MARGIN_SECONDS = 120
#: The range the user id of a job is drawn from: no account of the image or the host has one of these.
JOB_UID_RANGE = (200_000, 299_999)
#: The user id of an install job: always the same one, so that the next install can replace what the last one wrote in the tools volume.
#: Outside :data:`JOB_UID_RANGE`, so no other job ever runs as the owner of the tools; agent jobs mount them read-only anyway.
INSTALL_UID = 199_999
#: Environment names a job may not set: the entry sets them, and nothing of the application's own may come in.
RESERVED_ENV = frozenset({"PATH", "HOME", "LANG"})
RESERVED_ENV_PREFIX = "OPENARTIFACT_"
#: The variables that point a process to a proxy. The names are in three places (here, ``job_entry`` and the job script of external
#: agents), because the job's two programs import nothing of the application; a test holds the three together.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
#: What a job does not send through the proxy: itself.
NO_PROXY = "localhost,127.0.0.1,::1"
SIGNAL_MARK = "OPENARTIFACT_SIGNAL:"
#: The line before the signal mark on which the entry says how many processes of the job the OOM killer ended (job_entry has its own copy
#: of the text). Docker's ``OOMKilled`` comes by an event of its own, which can reach Docker after the end that ``wait`` returns on.
OOM_KILLS_MARK = "OPENARTIFACT_OOM_KILLS:"
#: The line on which a script job's entry hands the script's result back (ADR-118); the job_entry module has its own copy of the text.
RESULT_MARK = "OPENARTIFACT_RESULT:"
#: Room on a script job's stderr (which is the entry's channel only: the script's own streams are both stdout): the result line plus a margin.
SCRIPT_CHANNEL_BYTES = RESULT_MAX_BYTES + 64 * 1024
#: The most processes and threads a script job gets whatever the request asks (a Code node has no shell and starts no program).
SCRIPT_MAX_PROCESSES = 16
#: Directories no workspace may be or lie in: the system's, the Docker daemon's and its socket's.
SYSTEM_PATHS = (
    "/proc",
    "/sys",
    "/dev",
    "/run",
    "/var/run",
    "/etc",
    "/boot",
    "/var/lib/docker",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
)
#: Connections beyond the places that may wait for one; any more are refused at once (each may hold a 4 MiB request).
MAX_WAITING = 16


@dataclass(frozen=True)
class Workspace:
    """A directory of the host the operator gave a name: where it is, the most a job may do in it, and as whom."""

    name: str
    path: str
    access: Literal["read", "write"]
    uid: int | None = None


def parse_workspaces(text: str) -> dict[str, Workspace]:
    """``NAME=/abs/path:ro`` or ``:rw`` (optionally ``:uid=N``), separated by ``;``. :class:`ValueError` for a malformed entry."""
    found: dict[str, Workspace] = {}
    for part in (p.strip() for p in text.split(";")):
        if not part:
            continue
        name, equals, rest = part.partition("=")
        name = name.strip()
        pieces = rest.strip().split(":")
        if not equals or WORKSPACE_NAME.fullmatch(name) is None or len(pieces) not in (2, 3):
            raise ValueError(f"A workspace is NAME=/absolute/path:ro or :rw (got '{part[:60]}')")
        path, mode = pieces[0], pieces[1]
        pure = PurePosixPath(path)
        if (
            not pure.is_absolute()
            or ".." in pure.parts
            or str(pure) != path.rstrip("/")
            or path == "/"
        ):
            raise ValueError(f"The path of workspace {name} must be absolute, normalised and not /")
        if mode not in ("ro", "rw"):
            raise ValueError(f"The mode of workspace {name} is ro or rw")
        uid = None
        if len(pieces) == 3:
            key, _, value = pieces[2].partition("=")
            if key != "uid" or not value.isdigit() or not 1 <= int(value) <= 2**31 - 1:
                raise ValueError(f"Workspace {name}: the third part is uid=N with N > 0")
            uid = int(value)
        if name in found:
            raise ValueError(f"Workspace {name} is named twice")
        for other in found.values():  # a job on one would change what the other mounts (a symlink swapped in, Docker resolves it)
            if (
                pure == PurePosixPath(other.path)
                or pure.is_relative_to(other.path)
                or PurePosixPath(other.path).is_relative_to(pure)
            ):
                raise ValueError(
                    f"Workspaces {other.name} and {name} overlap: give each its own directory"
                )
        if any(pure == PurePosixPath(p) or pure.is_relative_to(p) for p in SYSTEM_PATHS):
            raise ValueError(f"The path of workspace {name} is a directory of the system")
        found[name] = Workspace(name, str(pure), "write" if mode == "rw" else "read", uid)
    return found


class RunnerSettings(BaseSettings):
    """The runner's configuration (``OPENARTIFACT_RUNNER_*``); the application's settings are not read."""

    model_config = SettingsConfigDict(
        env_prefix="OPENARTIFACT_RUNNER_", env_file=None, extra="ignore"
    )

    #: Where the runner listens; the directory is the volume it shares with the application.
    socket: Path = Path("/run/openartifact-runner/runner.sock")
    docker_socket: str = "/var/run/docker.sock"
    #: The image every job runs in (in compose: the application's own). It must be there: the runner pulls nothing.
    image: str = ""
    #: The label value of this runner's containers: a second OpenArtifact on the same Docker host needs another one.
    scope: str = Field(default="openartifact", pattern=r"[a-z][a-z0-9_.-]{0,62}")
    max_parallel: int = Field(default=4, ge=1, le=256)
    # the ceilings: a request asks for at most these
    memory_max_mb: int = Field(default=2048, ge=16, le=65536)
    processes_max: int = Field(default=512, ge=1, le=4096)
    cpus_max: float = Field(default=2.0, gt=0, le=64)
    timeout_max_seconds: int = Field(default=600, ge=1, le=3600)
    file_max_mb: int = Field(default=1024, ge=1, le=10240)
    open_files_max: int = Field(default=4096, ge=16, le=65536)
    output_max_bytes: int = Field(default=64 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024)
    #: Size of a job's own tmpfs ``/job`` (MiB) and of its ``/tmp``; both count against the job's memory.
    job_directory_mb: int = Field(default=256, ge=1, le=16384)
    #: The Docker network a job joins when it asks for network and the application allows it; empty: no job gets network.
    network: str = Field(default="", pattern=r"([a-zA-Z0-9][a-zA-Z0-9_.-]{0,62})?")
    #: The workspaces: ``NAME=/abs/path:ro;OTHER=/abs/path:rw:uid=1000``.
    workspaces: str = ""
    # ── external coding agents (ADR-116) ──
    #: The image of agent and install jobs (compose: the agent image, pulled by a service that ends at once). Empty: none runs.
    agent_image: str = ""
    #: The named Docker volume with the CLIs (compose: ``agent-tools``): read-only in agent jobs, read-write in the install job.
    tools_volume: str = Field(default="", pattern=r"([a-zA-Z0-9][a-zA-Z0-9_.-]{0,62})?")
    #: The named Docker volume with the relay's socket (compose: ``relay-socket``, ADR-184): added to an agent job, read-only at
    #: :data:`~openartifact.runtime.protocol.RELAY_MOUNT`, only when its request has the flag ``relay``. Empty: no job gets the relay.
    relay_volume: str = Field(
        default="", pattern=r"^([a-zA-Z0-9][a-zA-Z0-9_.-]{0,62})?$"
    )  # anchored: pydantic only searches, and a path or a mode would pass
    #: The Docker network of agent and install jobs that ask for network and the application allows it; a network of its own, with
    #: no other container in it. Empty: no agent job gets network.
    agent_network: str = Field(default="", pattern=r"([a-zA-Z0-9][a-zA-Z0-9_.-]{0,62})?")
    #: The proxy that agent and install jobs on the agent network send their traffic through (``http://host:port``, no credentials, no
    #: path), when the operator runs the network as an internal one with an egress proxy in it (compose profile ``egress``). Empty: the
    #: jobs get no proxy variables, as before. The proxy is only an address: what keeps a job in is that its network is internal.
    agent_proxy: str = Field(
        default="", pattern=r"^(http://[a-z0-9][a-z0-9_.-]{0,62}:[0-9]{1,5})?$"
    )
    #: The longest an agent job may run (its hard time limit; an unreachable model server makes the CLI retry for minutes).
    agent_timeout_max_seconds: int = Field(default=1800, ge=1, le=3600)


@functools.cache
def _installer_source() -> str:
    """The text of the installer: the code of every install job (ADR-116)."""
    return Path(installer.__file__).read_text(encoding="utf-8")


def _clamp(limits: JobLimits, settings: RunnerSettings, kind: JobKind = "code") -> JobLimits:
    ceiling = (
        settings.timeout_max_seconds
        if kind in ("code", "script")
        else settings.agent_timeout_max_seconds
    )
    processes = min(limits.processes, settings.processes_max)
    if kind == "script":
        processes = min(processes, SCRIPT_MAX_PROCESSES)
    return JobLimits(
        timeout_seconds=min(limits.timeout_seconds, ceiling),
        memory_mb=min(limits.memory_mb, settings.memory_max_mb),
        processes=processes,
        cpus=min(limits.cpus, settings.cpus_max),
        file_mb=min(limits.file_mb, settings.file_max_mb),
        open_files=min(limits.open_files, settings.open_files_max),
        output_bytes=min(limits.output_bytes, settings.output_max_bytes),
    )


def container_definition(
    settings: RunnerSettings,
    job_id: str,
    limits: JobLimits,
    uid: int,
    network: str | None,
    workspace: tuple[Workspace, Literal["read", "write"]] | None,
    deadline: int,
    kind: JobKind = "code",
    relay: bool = False,
) -> dict[str, Any]:
    """The whole definition of a job's container. Every option is fixed here; the arguments are already checked and lowered."""
    mib = 1024 * 1024
    binds = []
    if kind in (
        "agent",
        "install",
    ):  # the tools: the CLIs an agent runs; only the install job may change them
        binds.append(f"{settings.tools_volume}:/tools:{'rw' if kind == 'install' else 'ro'}")
    if (
        relay and kind == "agent" and settings.relay_volume
    ):  # the relay's socket (ADR-184): read-only, and for the agent job that asked for it only
        binds.append(f"{settings.relay_volume}:{RELAY_MOUNT}:ro")
    if workspace is not None:
        place, access = workspace
        binds.append(f"{place.path}:/workspace:{'rw' if access == 'write' else 'ro'}")
    directory = settings.job_directory_mb
    # a script job's /job is noexec: nothing the script writes there can be run or mapped as native code (ADR-118)
    job_mount = "rw,nosuid,nodev,noexec" if kind == "script" else "rw,nosuid,nodev"
    host_config: dict[str, Any] = {
        "NetworkMode": "none"
        if kind == "script"
        else network or "none",  # a script job has no network, whatever is passed
        "ReadonlyRootfs": True,
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"],
        "Privileged": False,
        "Init": True,
        "IpcMode": "private",
        "PidMode": "",
        "UsernsMode": "",
        "PidsLimit": limits.processes,
        "Memory": limits.memory_mb * mib,
        "MemorySwap": limits.memory_mb * mib,  # no swap beyond the memory limit
        "NanoCpus": int(limits.cpus * 1_000_000_000),
        "Ulimits": [
            {"Name": "nofile", "Soft": limits.open_files, "Hard": limits.open_files},
            {"Name": "fsize", "Soft": limits.file_mb * mib, "Hard": limits.file_mb * mib},
            {"Name": "core", "Soft": 0, "Hard": 0},
            {"Name": "cpu", "Soft": limits.timeout_seconds + 5, "Hard": limits.timeout_seconds + 6},
        ],
        "Tmpfs": {
            "/job": f"{job_mount},size={directory}m,mode=0700,uid={uid},gid={uid}",
            "/tmp": f"rw,nosuid,nodev,noexec,size={directory}m,mode=1777",
        },
        "Binds": binds,
        "LogConfig": {
            "Type": "none",
            "Config": {},
        },  # the output goes to the runner only, never into a log of the host
        "AutoRemove": False,
        "RestartPolicy": {"Name": "no"},
        "OomKillDisable": False,
    }
    definition: dict[str, Any] = {
        "Image": settings.image if kind in ("code", "script") else settings.agent_image,
        "Entrypoint": ["python", "-I", "-m", "openartifact.runtime.job_entry"],
        "Cmd": [],
        "User": f"{uid}:{uid}",
        "WorkingDir": "/job",
        "Env": ["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "HOME=/job"],
        "Hostname": "job",
        "AttachStdin": True,
        "AttachStdout": True,
        "AttachStderr": True,
        "OpenStdin": True,
        "StdinOnce": True,
        "Tty": False,
        "NetworkDisabled": network is None or kind == "script",
        "Labels": {
            LABEL_SCOPE: settings.scope,
            LABEL_JOB: job_id,
            LABEL_DEADLINE: str(deadline),
        },
        "HostConfig": host_config,
    }
    if network is not None and kind in ("agent", "install") and settings.agent_proxy:
        proxy = settings.agent_proxy
        definition["Env"] += [
            f"{name}={NO_PROXY if name.lower() == 'no_proxy' else proxy}"
            for name in PROXY_VARIABLES
        ]
    if (
        kind == "agent"
    ):  # a volume of the job's own: the image's /workspace (mode 1777) is copied into it, and it goes with the container
        definition["Volumes"] = {"/workspace": {}}
    return definition


class _Stream:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.head = bytearray()
        self.tail = b""
        self.cut = False

    def add(self, chunk: bytes) -> None:
        room = self.limit - len(self.head)
        if room > 0:
            self.head += chunk[:room]
        if len(chunk) > max(room, 0):
            self.cut = True
        self.tail = (self.tail + chunk)[-TAIL_BYTES:]

    def output(self) -> StreamOutput:
        return StreamOutput(
            head=self.head.decode("utf-8", errors="replace"),
            tail=self.tail.decode("utf-8", errors="replace"),
            cut=self.cut,
        )


def _take_signal(stream: StreamOutput) -> tuple[StreamOutput, int | None]:
    """The signal the entry reported on the last line of stderr, and stderr without that line."""
    return _take_mark(stream, SIGNAL_MARK)


def _take_mark(stream: StreamOutput, mark: str) -> tuple[StreamOutput, int | None]:
    """The number the entry wrote after ``mark`` on the last line of stderr, and stderr without that line."""

    def strip(text: str) -> tuple[str, int | None]:
        lines = text.rstrip("\n").split("\n")
        number = lines[-1][len(mark) :].strip()
        if not lines[-1].startswith(mark) or not number.isdigit():
            return text, None
        rest = "\n".join(lines[:-1]).rstrip("\n")  # the entry wrote a line break before its mark
        return (rest + "\n" if rest else ""), int(number)

    tail, number = strip(stream.tail)
    if number is None:
        return stream, None
    head, _ = strip(stream.head)
    return StreamOutput(head=head, tail=tail, cut=stream.cut), number


def _take_result(stream: StreamOutput) -> tuple[StreamOutput, str | None]:
    """The result a script job's entry wrote on its channel (the last line that starts with the mark), and the channel without it.

    The channel is the entry's alone, so nothing here is the script's output; whatever the script wrote to it by a way round is its own
    result and is checked by the application like any other."""
    if (
        stream.cut
    ):  # more than the result may be: the application is told there is none, never a piece of one
        return StreamOutput(), None
    lines = stream.head.split("\n")
    found = [i for i, line in enumerate(lines) if line.startswith(RESULT_MARK)]
    if not found:
        return stream, None
    text = lines[found[-1]][len(RESULT_MARK) :]
    rest = "\n".join(line for i, line in enumerate(lines) if i not in found).strip("\n")
    return StreamOutput(head=rest + "\n" if rest else "", tail=""), text


class Runner:
    """Runs jobs as containers; one instance per process."""

    def __init__(self, settings: RunnerSettings, docker: DockerClient | None = None) -> None:
        if not settings.image:
            raise ValueError("OPENARTIFACT_RUNNER_IMAGE names the image jobs run in")
        self.settings = settings
        self.workspaces = parse_workspaces(settings.workspaces)
        self.docker = docker or DockerClient(settings.docker_socket)
        self._slots = asyncio.Semaphore(settings.max_parallel)
        self._live: set[str] = set()
        #: Connections being served or waiting; beyond ``max_parallel + MAX_WAITING`` a connection is refused before it is read.
        self._connections = 0
        self._server: asyncio.AbstractServer | None = None
        self._sweeper: asyncio.Task[None] | None = None
        #: Why agent jobs may not join the agent network (set at the start, when a proxy is configured and the network is not internal).
        self._agent_network_problem: str | None = None

    async def check_agent_network(self) -> None:
        """With a proxy configured, the agent network must be an internal one: the proxy is only an address, and a job on an open
        network can go around it. Otherwise agent jobs that ask for network are refused, with the reason."""
        self._agent_network_problem = None
        settings = self.settings
        if not settings.agent_proxy:
            return
        name = settings.agent_network
        try:
            internal = await self.docker.network_internal(name) if name else None
        except DockerError:
            internal = None
            reason = f"the network {name} could not be looked at"
        else:
            reason = (
                f"the network {name or '(none)'} does not exist"
                if internal is None
                else f"the network {name} is not internal"
            )
        if internal is True:
            return
        self._agent_network_problem = (
            f"OPENARTIFACT_RUNNER_AGENT_PROXY is set, but {reason}: "
            "a job on a network that has a way out could go around the proxy"
        )
        logger.error("%s; agent jobs that ask for network are refused", self._agent_network_problem)

    # ── checks of a request ─────────────────────────────────────────

    def check(
        self, request: JobRequest
    ) -> tuple[JobLimits, str | None, tuple[Workspace, Literal["read", "write"]] | None]:
        """The limits, network and workspace a request gets; :class:`_RefusedError` when it may not run."""
        if (
            request.kind == "script"
        ):  # ADR-118: nothing but the code and its run context; a request that asks for more is refused
            for asked, what in (
                (request.network, "network access"),
                (request.workspace is not None, "workspace"),
                (bool(request.env), "secrets or environment variables"),
            ):
                if asked:
                    raise _RefusedError(
                        f"A script job gets no {what}: it has no network, no workspace and no secrets",
                        "permission_denied",
                    )
            if request.language != "python":
                raise _RefusedError("A script job is Python only", "invalid_input")
        for name, value in request.env.items():
            if (
                ENV_NAME.fullmatch(name) is None
                or name in RESERVED_ENV
                or name.startswith(RESERVED_ENV_PREFIX)
            ):
                raise _RefusedError(
                    f"'{name[:64]}' cannot be an environment variable of a job", "invalid_input"
                )
            if "\x00" in value:
                raise _RefusedError(
                    "A value of the job's environment holds a NUL character", "invalid_input"
                )
        if request.kind in ("agent", "install"):
            for setting, name in (
                (self.settings.agent_image, "OPENARTIFACT_RUNNER_AGENT_IMAGE"),
                (self.settings.tools_volume, "OPENARTIFACT_RUNNER_TOOLS_VOLUME"),
            ):
                if not setting:
                    raise _RefusedError(
                        f"The runner has no external agents set up ({name})", "permission_denied"
                    )
        if request.relay:  # ADR-184: a flag like the network; the volume is the operator's setting, never the request's
            if request.kind != "agent":
                raise _RefusedError(
                    f"A {request.kind} job cannot use the relay: it is for the jobs of external coding agents",
                    "invalid_input",
                )
            if not self.settings.relay_volume:
                raise _RefusedError(
                    "The runner offers no relay to agent jobs (OPENARTIFACT_RUNNER_RELAY_VOLUME)",
                    "permission_denied",
                )
        if request.kind == "install":
            problem = installer.orders_problem(request.env)
            if problem is not None:
                raise _RefusedError(problem, "invalid_input")
            if request.context_json is not None:
                raise _RefusedError("An install job takes no run context", "invalid_input")
        network = None
        if request.network:
            offered, setting = (
                (self.settings.network, "OPENARTIFACT_RUNNER_NETWORK")
                if request.kind == "code"
                else (self.settings.agent_network, "OPENARTIFACT_RUNNER_AGENT_NETWORK")
            )
            if not offered:
                raise _RefusedError(
                    f"The runner offers no network to {'jobs' if request.kind == 'code' else 'agent jobs'} ({setting})",
                    "permission_denied",
                )
            if request.kind != "code" and self._agent_network_problem:
                raise _RefusedError(self._agent_network_problem, "permission_denied")
            network = offered
        workspace = None
        if request.workspace is not None:
            place = self.workspaces.get(request.workspace.name)
            if place is None:
                raise _RefusedError(
                    f"There is no workspace named {request.workspace.name}", "permission_denied"
                )
            if request.workspace.access == "write" and place.access != "write":
                raise _RefusedError(f"Workspace {place.name} is read only", "permission_denied")
            workspace = (place, request.workspace.access)
        return _clamp(request.limits, self.settings, request.kind), network, workspace

    # ── one job ─────────────────────────────────────────────────────

    async def run(self, request: JobRequest) -> JobOutcome:
        try:
            limits, network, workspace = self.check(request)
        except _RefusedError as refused:
            return refusal(refused.message, refused.kind)
        try:
            async with asyncio.timeout(limits.timeout_seconds):
                await self._slots.acquire()
        except TimeoutError:
            return refusal(
                "Every place of the runner stayed taken for the job's whole timeout", "unavailable"
            )
        try:
            return await self._run_container(request, limits, network, workspace)
        finally:
            self._slots.release()

    async def _run_container(
        self,
        request: JobRequest,
        limits: JobLimits,
        network: str | None,
        workspace: tuple[Workspace, Literal["read", "write"]] | None,
    ) -> JobOutcome:
        uid = (
            INSTALL_UID
            if request.kind == "install"
            else workspace[0].uid
            if workspace and workspace[0].uid
            else secrets.randbelow(JOB_UID_RANGE[1] - JOB_UID_RANGE[0]) + JOB_UID_RANGE[0]
        )
        deadline = int(time.time()) + limits.timeout_seconds + DEADLINE_MARGIN_SECONDS
        definition = container_definition(
            self.settings,
            request.job_id,
            limits,
            uid,
            network,
            workspace,
            deadline,
            request.kind,
            request.relay,
        )
        try:
            container = await self.docker.create(definition)
        except DockerError as error:
            logger.warning("Job %s: the container could not be created (%s)", request.job_id, error)
            if (
                error.status == 404
            ):  # no such image: the runner pulls nothing, so say where it is missing
                return refusal(
                    f"The job's image {definition['Image']} is not on this Docker host "
                    "(the runner pulls nothing: compose has a service that does)",
                    "unavailable",
                )
            return refusal("The job's container could not be created", "unavailable")
        self._live.add(container)
        started = time.monotonic()
        script = request.kind == "script"
        # a script job's stderr is the entry's channel (its result and the signal mark); the script's own two streams both arrive on stdout
        stdout = _Stream(limits.output_bytes)
        stderr = _Stream(SCRIPT_CHANNEL_BYTES if script else limits.output_bytes)
        timed_out = False
        try:
            async with self.docker.attach(container) as attached:
                await self.docker.start(container)
                # an install job runs the installer of this very code, never the text of the request
                order = {
                    "language": "python" if request.kind == "install" else request.language,
                    "code": _installer_source() if request.kind == "install" else request.code,
                    "context_json": request.context_json,
                    "env": request.env,
                    "kind": request.kind,
                    # a script job's input files: names and texts, placed by the entry under ``in/``; never a place the request chose
                    "input_files": [
                        {"path": item.path, "content": item.content} for item in request.input_files
                    ],
                }
                try:  # UTF-8 as it is: the escaped form of a large text would not fit the entry's bound
                    payload = json.dumps(order, ensure_ascii=False).encode("utf-8")
                except (
                    UnicodeEncodeError
                ):  # a lone surrogate in the request: the escaped form carries it
                    payload = json.dumps(order).encode("utf-8")
                try:
                    async with asyncio.timeout(limits.timeout_seconds):
                        await attached.send_stdin(payload)
                        async for kind, chunk in attached.frames():
                            (stderr if kind == 2 else stdout).add(chunk)
                except TimeoutError:
                    timed_out = True
                    await self.docker.kill(container)
            async with asyncio.timeout(30):
                exit_code = await self.docker.wait(container)
                state = (await self.docker.inspect(container)).get("State") or {}
        except (DockerError, OSError, TimeoutError) as error:
            logger.warning(
                "Job %s: the container failed (%s)", request.job_id, type(error).__name__
            )
            return refusal("The job's container failed", "unavailable")
        finally:
            await asyncio.shield(self._remove(container))
        duration = time.monotonic() - started
        err, number = _take_signal(stderr.output())
        err, oom_kills = _take_mark(err, OOM_KILLS_MARK)  # the line before the signal mark
        result_text: str | None = None
        if script:
            err, result_text = _take_result(err)
        # Docker's flag can still be on its way when ``wait`` returns; the entry counted the kills before the container ended
        out_of_memory = bool(state.get("OOMKilled")) or bool(oom_kills)
        logger.info(
            "Job %s: %s %s, exit %s%s%s, %.2f s",
            request.job_id,
            request.kind,
            request.language,
            exit_code,
            ", timed out" if timed_out else "",
            ", out of memory" if out_of_memory else "",
            duration,
        )
        return JobOutcome(
            exit_code=exit_code,
            signal=number if not timed_out else None,
            stdout=stdout.output(),
            stderr=err,
            timed_out=timed_out,
            out_of_memory=out_of_memory,
            duration=duration,
            result=result_text if not timed_out else None,
        )

    async def _remove(self, container: str) -> None:
        try:
            await self.docker.remove(container)
        except DockerError as error:
            logger.error(
                "Container %s could not be removed (%s); the sweep tries again",
                container[:12],
                error,
            )
            return
        self._live.discard(container)

    # ── what nobody follows any more ────────────────────────────────

    async def sweep(self, *, everything: bool = False) -> int:
        """Remove this scope's containers past their deadline (``everything``: all of them, at the start); the number removed."""
        removed = 0
        now = int(time.time())
        for found in await self.docker.list_labelled(f"{LABEL_SCOPE}={self.settings.scope}"):
            container = str(found.get("Id") or "")
            labels = found.get("Labels") or {}
            deadline = str(labels.get(LABEL_DEADLINE) or "0")
            past = not deadline.isdigit() or int(deadline) < now
            if container and (everything or past):
                try:
                    await self.docker.remove(container)
                    removed += 1
                except DockerError:
                    continue
        if removed:
            logger.warning("Removed %d job container(s) nobody followed any more", removed)
        return removed

    async def _sweep_forever(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            with contextlib.suppress(DockerError, OSError):
                await self.sweep()

    # ── the socket ──────────────────────────────────────────────────

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection: a request line, then the outcome; the end of the connection ends the job."""
        self._connections += 1
        try:
            if self._connections > self.settings.max_parallel + MAX_WAITING:
                outcome = refusal(
                    "The runner has too many jobs waiting; try again later", "unavailable"
                )
            else:
                outcome = await self._serve_one(reader)
            writer.write(outcome.model_dump_json().encode("utf-8") + b"\n")
            with contextlib.suppress(ConnectionError):
                await writer.drain()
        except asyncio.CancelledError:
            raise
        except Exception:  # one connection must never end the runner
            logger.exception("A connection failed")
        finally:
            self._connections -= 1
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _serve_one(self, reader: asyncio.StreamReader) -> JobOutcome:
        try:
            line = await reader.readline()
        except (ValueError, asyncio.LimitOverrunError):
            return refusal(f"The request is larger than {MAX_REQUEST_BYTES} bytes", "invalid_input")
        try:
            request = JobRequest.model_validate_json(line)
        except ValidationError:
            return refusal("The request is not a job this runner understands", "invalid_input")
        job = asyncio.create_task(self.run(request))
        gone = asyncio.create_task(
            reader.read(1)
        )  # the application keeps the connection open while it waits
        done, _ = await asyncio.wait({job, gone}, return_when=asyncio.FIRST_COMPLETED)
        if job in done:
            gone.cancel()
            return job.result()
        job.cancel()  # the application went away: the job ends now (its container is removed in _run_container)
        with contextlib.suppress(asyncio.CancelledError):
            await job
        return refusal("The application closed the connection", "refused")

    async def start(self) -> None:
        path = self.settings.socket
        needed = max(profile.floor_memory_mb for profile in PROFILES.values())
        if self.settings.memory_max_mb < needed:
            # the ceiling wins over the floor of a kind (it protects the host), so say at the start what an operator would otherwise find out
            # from a job that the kernel killed
            logger.warning(
                "The memory ceiling OPENARTIFACT_RUNNER_MEMORY_MAX_MB=%d is below the %d MiB that an agent job needs at least: "
                "such a job gets only the ceiling, whatever OPENARTIFACT_CODE_MEMORY_LIMIT_MB asks for, and may be stopped for its memory",
                self.settings.memory_max_mb,
                needed,
            )
        await self.check_agent_network()
        await self.sweep(
            everything=True
        )  # a runner before this one may have left containers behind
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        self._server = await asyncio.start_unix_server(
            self.handle, path=str(path), limit=MAX_REQUEST_BYTES + 1
        )
        os.chmod(path, 0o660)
        self._sweeper = asyncio.create_task(self._sweep_forever())
        if not await self.docker.image_exists(self.settings.image):
            logger.error(
                "The image %s is not on this Docker host: every job will fail", self.settings.image
            )
        logger.info(
            "Runner listening on %s (image %s, %d at a time, network %s, workspaces %s)",
            path,
            self.settings.image,
            self.settings.max_parallel,
            self.settings.network or "none",
            ", ".join(sorted(self.workspaces)) or "none",
        )
        if self.settings.agent_image:
            if not await self.docker.image_exists(self.settings.agent_image):
                logger.error(
                    "The agent image %s is not on this Docker host: agent jobs will fail",
                    self.settings.agent_image,
                )
            logger.info(
                "External agents: image %s, tools volume %s, relay volume %s, network %s, proxy %s, at most %d s",
                self.settings.agent_image,
                self.settings.tools_volume or "none",
                self.settings.relay_volume or "none",
                self.settings.agent_network or "none",
                self.settings.agent_proxy or "none",
                self.settings.agent_timeout_max_seconds,
            )

    async def stop(self) -> None:
        if self._sweeper is not None:
            self._sweeper.cancel()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for container in list(self._live):
            await self._remove(container)


class _RefusedError(Exception):
    def __init__(
        self,
        message: str,
        kind: Literal["invalid_input", "permission_denied", "unavailable", "refused", "unknown"],
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind


async def serve(settings: RunnerSettings) -> None:
    runner = Runner(settings)
    await runner.start()
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stopping.set)
    await stopping.wait()
    await runner.stop()


def main(argv: Mapping[str, str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = RunnerSettings()
        Runner(settings)  # checks the configuration before anything listens
    except (ValueError, ValidationError) as error:
        sys.stderr.write(f"The runner cannot start: {error}\n")
        sys.exit(2)
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
