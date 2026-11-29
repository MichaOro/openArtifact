"""The entry of a job's container (ADR-113): ``python -I -m openartifact.runtime.job_entry``.

It reads the job from stdin (one JSON object: language, code, context, the job's environment), writes the code and
``context.json`` into the job's private tmpfs ``/job``, and starts the code there with nothing in its environment but ``PATH``,
``LANG``, ``HOME`` and the job's secrets (the image's own variables are not handed on). It waits for the code and exits with
its exit code; when a signal ended the code, the last line on stderr says which, because a container's exit code cannot tell
``kill -9`` from ``exit 137``. When this process ends, the container ends, and with it every process of the job: the init of
the container is its PID 1, and the end of a PID namespace's init kills everything in it.

It imports nothing of the application: the image's copy of the package is not trusted to be the one that sent the job.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys

JOB_DIRECTORY = "/job"
SIGNAL_MARK = "OPENARTIFACT_SIGNAL:"
MAX_INPUT_BYTES = 4 * 1024 * 1024
#: The exit code of the entry itself when the job cannot even start (a broken request): not an exit code a script would choose.
ENTRY_FAILED = 120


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
    del raw, job, code, env_extra  # the entry keeps nothing of the job it does not need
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
