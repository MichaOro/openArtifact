"""The entry of a job's container (ADR-113): ``python -I -m openartifact.runtime.job_entry``.

It reads the job from stdin (one JSON object: language, code, context, the job's environment), writes the code and
``context.json`` into the job's private tmpfs ``/job``, and starts the code there with nothing in its environment but ``PATH``,
``LANG``, ``HOME`` and the job's secrets (the image's own variables are not handed on). It waits for the code and exits with
its exit code; when a signal ended the code, the last line on stderr says which, because a container's exit code cannot tell
``kill -9`` from ``exit 137``. When the kernel's OOM killer ended a process of the job while it ran, the line before says how many
(``OPENARTIFACT_OOM_KILLS:``): Docker's ``OOMKilled`` comes by an event of its own, which can reach Docker after the end of the
container, and the runner asks right after the end. When this process ends, the container ends, and with it every process of the job: the init of
the container is its PID 1, and the end of a PID namespace's init kills everything in it.

A job of kind ``script`` (the Code node, ADR-118) is started through ``script_host.py`` instead, in an empty working directory of its own
(``/job/work``): the script's two streams both go to stdout, and the script's result, which the host writes to a file, is handed on as
one line of stderr (``OPENARTIFACT_RESULT:``), which is the entry's channel alone. The runner takes it from there.

It imports nothing of the application: the image's copy of the package is not trusted to be the one that sent the job.
"""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys

JOB_DIRECTORY = "/job"
SIGNAL_MARK = "OPENARTIFACT_SIGNAL:"
#: The line before the signal mark (the runner has the same text): how many processes of the job the OOM killer ended while it ran.
OOM_KILLS_MARK = "OPENARTIFACT_OOM_KILLS:"
#: Where the entry finds its cgroup (cgroup v2: the line ``0::/path``) and the counters of its memory (``memory.events``).
CGROUP_LIST = "/proc/self/cgroup"
CGROUP_ROOT = "/sys/fs/cgroup"
#: The line that carries a script job's result (the runner has the same text); the host's file is read only up to this size.
RESULT_MARK = "OPENARTIFACT_RESULT:"
RESULT_MAX_BYTES = 16 * 1024 * 1024
WORK_DIRECTORY = os.path.join(JOB_DIRECTORY, "work")
RESULT_FILE = os.path.join(JOB_DIRECTORY, "result.json")
#: Where a script's input files are placed (ADR-119): ``in/`` of its working directory, read only.
INPUT_FOLDER_NAME = "in"
INPUT_DIRECTORY = os.path.join(WORK_DIRECTORY, INPUT_FOLDER_NAME)
MAX_INPUT_FILES = 50
MAX_INPUT_TEXT_BYTES = 2 * 1024 * 1024
MAX_INPUT_DEPTH = 8
SCRIPT_HOST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "script_host.py")
#: The request line of the runner is at most 16 MiB; the order made of it adds a few names.
MAX_INPUT_BYTES = 16 * 1024 * 1024 + 64 * 1024
#: The variables that point a process to a proxy. The runner sets them in the container of an agent or install job that joins an
#: internal network with an egress proxy; the entry hands them to such a job (and to no other kind), which the request cannot override.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
#: The exit code of the entry itself when the job cannot even start (a broken request): not an exit code a script would choose.
ENTRY_FAILED = 120


def _result_line() -> bytes | None:
    """The script's result as one line, ``None`` when the host wrote none; too large: an error envelope instead (never half a result)."""
    try:
        fd = os.open(RESULT_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        if info.st_size > RESULT_MAX_BYTES:
            text = f"The result is larger than {RESULT_MAX_BYTES // (1024 * 1024)} MiB"
            return json.dumps(
                {"ok": False, "error": {"type": "ResultTooLarge", "message": text, "line": None}}
            ).encode("utf-8")
        chunks = []
        while chunk := os.read(fd, 1024 * 1024):
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b" ".join(b"".join(chunks).replace(b"\r", b" ").split(b"\n")).strip()


def _oom_kills() -> int:
    """How many processes of this cgroup the OOM killer has ended (``oom_kill`` of its ``memory.events``, cgroup v2). The kernel counts a kill
    before it sends the signal, so once the job's process has been waited for, its own kill is counted. 0 where there is nothing to read (cgroup
    v1): the runner then has only Docker's ``OOMKilled``."""
    try:
        with open(CGROUP_LIST, encoding="utf-8") as file:
            path = next((line[3:].strip() for line in file if line.startswith("0::")), None)
        if path is None or ".." in path.split("/"):
            return 0
        with open(
            os.path.join(CGROUP_ROOT, path.lstrip("/"), "memory.events"), encoding="utf-8"
        ) as file:
            for line in file:
                name, _, value = line.partition(" ")
                if name == "oom_kill":
                    return int(value)
    except (OSError, ValueError):
        pass
    return 0


def _say_oom_kills(before: int) -> None:
    """The line of the OOM kills, when the count went up while the job ran; the signal mark, if any, follows it as the last line."""
    kills = _oom_kills() - before
    if kills > 0:
        sys.stderr.write(f"\n{OOM_KILLS_MARK} {kills}\n")
        sys.stderr.flush()


class InputFilesError(Exception):
    """An input file cannot be placed; the message is for the person (the entry says it on stderr, the node fails)."""


def _plain_path(path: object) -> list[str]:
    """The segments of an input file's path, or :class:`InputFilesError`: the runner and the application checked it already, this is the entry
    not trusting either (it imports nothing of the application): relative, plain segments, no ``..``, nothing that names a place."""
    if not isinstance(path, str) or not path or len(path) > 200 or "\x00" in path or "\\" in path:
        raise InputFilesError("An input file has a path that cannot be used")
    segments = path.split("/")
    if len(segments) > MAX_INPUT_DEPTH or any(part in ("", ".", "..") for part in segments):
        raise InputFilesError("An input file has a path that cannot be used")
    return segments


def place_input_files(items: object, folder: str = INPUT_DIRECTORY) -> None:
    """Put the input files into ``folder`` (made here, ``0o700`` while it is filled), each as a new file that is no link (``O_EXCL``, ``O_NOFOLLOW``)
    and readable only (``0o400``); then every folder of them is ``0o500``, so that the script, which runs as the same user, cannot write there without
    first changing a mode (the script host refuses that: it is a second layer, the first is that this is the job's own tmpfs). No files: no folder."""
    if not items:
        return
    if not isinstance(items, list) or len(items) > MAX_INPUT_FILES:
        raise InputFilesError("The input files cannot be placed (too many, or not a list)")
    total = 0
    folders: list[str] = []
    os.mkdir(folder, 0o700)
    folders.append(folder)
    seen: set[str] = set()
    for item in items:
        if (
            not isinstance(item, dict)
            or set(item) != {"path", "content"}
            or not isinstance(item["content"], str)
        ):
            raise InputFilesError("An input file is not a path with a text")
        segments = _plain_path(item["path"])
        raw = item["content"].encode("utf-8")
        total += len(raw)
        if total > MAX_INPUT_TEXT_BYTES or item["path"].casefold() in seen:
            raise InputFilesError("The input files are too large or one path is used twice")
        seen.add(item["path"].casefold())
        place = folder
        for part in segments[:-1]:
            place = os.path.join(place, part)
            try:
                os.mkdir(place, 0o700)
                folders.append(place)
            except FileExistsError:
                if os.path.islink(place) or not os.path.isdir(place):
                    raise InputFilesError("An input file's folder is a file or a link") from None
        target = os.path.join(place, segments[-1])
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
        try:
            view = memoryview(raw)
            while view:
                view = view[os.write(fd, view) :]
        finally:
            os.close(fd)
    for place in reversed(folders):  # the deepest first: a folder is closed after what is in it
        os.chmod(place, 0o500)


def _run_script(env: dict[str, str], input_files: object = None) -> int:
    """The Code node's job: the host runs the script in ``/job/work``; its result goes to stderr, then the signal mark if a signal ended it."""
    os.mkdir(WORK_DIRECTORY, 0o700)
    try:
        place_input_files(input_files)
    except (InputFilesError, OSError) as error:
        sys.stderr.write(
            f"{error if isinstance(error, InputFilesError) else 'The input files could not be placed'}\n"
        )
        return ENTRY_FAILED
    argv = [
        sys.executable,
        "-I",
        SCRIPT_HOST,
        os.path.join(JOB_DIRECTORY, "script.py"),
        os.path.join(JOB_DIRECTORY, "context.json"),
        RESULT_FILE,
    ]
    for name in ("SIGPIPE", "SIGXFSZ"):
        signal.signal(getattr(signal, name), signal.SIG_DFL)
    oom_kills = _oom_kills()
    try:
        process = subprocess.Popen(
            argv,
            cwd=WORK_DIRECTORY,
            env={**env, "HOME": WORK_DIRECTORY},
            stdin=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,  # the script's errors are output like its prints; stderr stays the entry's
        )
    except OSError:
        sys.stderr.write("The code could not be started\n")
        return ENTRY_FAILED
    code_returned = process.wait()
    sys.stdout.flush()
    line = _result_line()
    if line is not None:
        sys.stderr.buffer.write(b"\n" + RESULT_MARK.encode("ascii") + line + b"\n")
        sys.stderr.flush()
    _say_oom_kills(oom_kills)
    if code_returned < 0:
        sys.stderr.write(f"\n{SIGNAL_MARK} {-code_returned}\n")
        return 128 + (-code_returned)
    return code_returned


def main() -> int:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        sys.stderr.write("The job is too large\n")
        return ENTRY_FAILED
    try:
        job = json.loads(raw)
        language, code = job["language"], job["code"]
        env_extra = {str(k): str(v) for k, v in dict(job.get("env") or {}).items()}
        context = job.get("context_json")
        kind = str(job.get("kind") or "code")
        input_files = job.get("input_files")
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.stderr.write("The job cannot be read\n")
        return ENTRY_FAILED
    if language not in ("sh", "python"):
        sys.stderr.write("The language cannot run here\n")
        return ENTRY_FAILED
    script = os.path.join(JOB_DIRECTORY, "script.py" if language == "python" else "script.sh")
    with open(script, "w", encoding="utf-8") as file:
        file.write(code)
    if isinstance(context, str):
        path = os.path.join(JOB_DIRECTORY, "context.json")
        with open(path, "w", encoding="utf-8") as file:
            file.write(context)
        os.chmod(path, 0o400)
    env = {
        **env_extra,
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": JOB_DIRECTORY,
    }
    if kind in ("agent", "install"):
        env.update({name: os.environ[name] for name in PROXY_VARIABLES if name in os.environ})
    argv = [sys.executable, "-I", script] if language == "python" else ["sh", script]
    for name in ("SIGPIPE", "SIGXFSZ"):  # Python ignores these; the code gets the defaults
        signal.signal(getattr(signal, name), signal.SIG_DFL)
    del raw, job, code  # the entry keeps nothing of the job it does not need
    if (
        kind == "script"
    ):  # no secrets, no extra environment: the runner refused a request that had any
        del env_extra
        return _run_script({"PATH": env["PATH"], "LANG": env["LANG"]}, input_files)
    del env_extra
    oom_kills = _oom_kills()
    try:
        process = subprocess.Popen(argv, cwd=JOB_DIRECTORY, env=env, stdin=subprocess.DEVNULL)
    except OSError:
        sys.stderr.write("The code could not be started\n")
        return ENTRY_FAILED
    code_returned = process.wait()
    _say_oom_kills(oom_kills)
    if code_returned < 0:
        sys.stderr.flush()
        sys.stderr.write(f"\n{SIGNAL_MARK} {-code_returned}\n")
        return 128 + (-code_returned)
    return code_returned


if __name__ == "__main__":
    sys.exit(main())
