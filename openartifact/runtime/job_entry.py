"""The entry of a job's container (ADR-113): ``python -I -m openartifact.runtime.job_entry``.

It reads the job from stdin (one JSON object: language, code, context, the job's environment), writes the code and
``context.json`` into the job's private tmpfs ``/job``, and starts the code there with nothing in its environment but ``PATH``,
``LANG``, ``HOME`` and the job's secrets (the image's own variables are not handed on). It waits for the code and exits with
its exit code; when a signal ended the code, the last line on stderr says which, because a container's exit code cannot tell
``kill -9`` from ``exit 137``. When this process ends, the container ends, and with it every process of the job: the init of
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
#: The line that carries a script job's result (the runner has the same text); the host's file is read only up to this size.
RESULT_MARK = "OPENARTIFACT_RESULT:"
RESULT_MAX_BYTES = 16 * 1024 * 1024
WORK_DIRECTORY = os.path.join(JOB_DIRECTORY, "work")
RESULT_FILE = os.path.join(JOB_DIRECTORY, "result.json")
SCRIPT_HOST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "script_host.py")
MAX_INPUT_BYTES = 4 * 1024 * 1024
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


def _run_script(env: dict[str, str]) -> int:
    """The Code node's job: the host runs the script in ``/job/work``; its result goes to stderr, then the signal mark if a signal ended it."""
    os.mkdir(WORK_DIRECTORY, 0o700)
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
    argv = [sys.executable, "-I", script] if language == "python" else ["sh", script]
    for name in ("SIGPIPE", "SIGXFSZ"):  # Python ignores these; the code gets the defaults
        signal.signal(getattr(signal, name), signal.SIG_DFL)
    del raw, job, code  # the entry keeps nothing of the job it does not need
    if (
        kind == "script"
    ):  # no secrets, no extra environment: the runner refused a request that had any
        del env_extra
        return _run_script({"PATH": env["PATH"], "LANG": env["LANG"]})
    del env_extra
    try:
        process = subprocess.Popen(argv, cwd=JOB_DIRECTORY, env=env, stdin=subprocess.DEVNULL)
    except OSError:
        sys.stderr.write("The code could not be started\n")
        return ENTRY_FAILED
    code_returned = process.wait()
    if code_returned < 0:
        sys.stderr.flush()
        sys.stderr.write(f"\n{SIGNAL_MARK} {-code_returned}\n")
        return 128 + (-code_returned)
    return code_returned


if __name__ == "__main__":
    sys.exit(main())
