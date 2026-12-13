"""The job script of an external coding agent (ADR-116): the one program an agent job runs. It is a constant of the application.

The runner starts it in the agent image (``python -I script.py``, as a random user id, read-only root, ``HOME=/job``). It imports
nothing of the application and uses the standard library only. What it does is in the *order* in ``/job/context.json`` (written by the
job's entry, mode 0400), which the adapter builds; what it needs secret comes in the environment of the job:

* ``AGENT_MODEL_KEY``: the model key. It goes into the environment of the **CLI process only**, under the name the order gives
  (``key_env``). The agent can read it there: the CLI's tools are its children.
* ``AGENT_GIT_TOKEN``: the token for git. It is in the environment of the **clone**, of the **push** and, for a branch the user named, of the
  look at the remote before the clone (``ls-remote``) and after a refused push; never of the CLI.

Both are taken out of this process's environment at the start, and the process makes itself non-dumpable (``PR_SET_DUMPABLE=0``), so
that a child of the same user id cannot read ``/proc/<this pid>/environ`` or ``/proc/<this pid>/mem``. Neither value is ever in an
argument, in a URL or in a file: git asks for the token through the ``GIT_ASKPASS`` helper of the image.

Steps (each prints one ``OA-STEP`` line): clone the repository (when the order has one) and make a new branch; run the CLI with the
prompt on its standard input and relay its standard output line by line; commit and push the new branch (only when the CLI ended with
status 0 and the order asks for it). The name of the branch is made by the engine, or named by the user (``git.named``, ADR-183): then the
job looks at the remote first (the default branch and whether the name is taken), refuses both, and pushes with the expectation that the
branch is not there, so that it creates the branch and can never change one that exists.
Last, ``OA-GIT`` (what was pushed) and ``OA-LAST`` (the last JSON line of the CLI whose ``type``
the order names, shortened to fit the runner's tail) are printed. The *meaning* of the CLI's output is the adapter's, never this script's.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ORDER_PATH = "/job/context.json"
HOME = "/job"
WORKSPACE = "/workspace"
MODEL_KEY_VARIABLE = "AGENT_MODEL_KEY"
GIT_TOKEN_VARIABLE = "AGENT_GIT_TOKEN"
#: The variables that point a process to the egress proxy of the agent network (the runner puts them in the container, the entry hands
#: them to this script). Every process of the job starts from :func:`base_environment`, so this is the one place they are handed on.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
STEP_MARK, GIT_MARK, LAST_MARK = "OA-STEP ", "OA-GIT ", "OA-LAST "
#: The tail the runner keeps of a job's output is 2 MiB (``runtime.protocol.TAIL_BYTES``): ``OA-GIT`` and ``OA-LAST`` must fit in it together. The last line holds the
#: answer of the coding agent, a content text of at most 100,000 characters, which JSON escapes to 12 bytes a character at most: 1.5 MB hold it whole (ADR-142, second
#: pass; it was 4,500 bytes, and the answer came back cut with ``result_truncated``). The value at the default sizes: the order names the limit in effect
#: (``echo_last.limit_bytes``, ``limits.RunLimits.external_answer_bytes``: a content text of the length the run froze, ADR-178 addendum 3); the tail is 4 MiB.
LAST_LIMIT_BYTES = 1_500_000
#: The most an order may name for the last line: it and ``OA-GIT`` fit the runner's tail of 4 MiB (``runtime.protocol.TAIL_BYTES``).
LAST_MOST_BYTES = 4 * 1024 * 1024 - 64 * 1024
GIT_LIMIT_BYTES = 2500
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")
#: A repository address: https, a host, no user name or password, a path.
GIT_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._/~%-]+")
#: The configuration of a cloned repository as git writes it. Anything else in ``.git/config`` was put there by someone since
#: (the agent can write it): ``core.fsmonitor``, ``core.sshCommand``, ``credential.*``, ``url.*.insteadOf``, ``include.path`` ...
#: would run a program or send the token elsewhere, so the push is refused.
CONFIG_ALLOWED = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|precomposeunicode)"
    r"|remote\.origin\.(url|fetch)"
    r"|branch\.[A-Za-z0-9._/-]+\.(remote|merge)"
)
EXIT_ORDER, EXIT_CLONE, EXIT_CLI_MISSING, EXIT_CLI_START, EXIT_PUSH = 10, 11, 12, 13, 14
#: The name of a branch the user gave is refused (the default branch, a name that is taken); the reason is in ``OA-GIT``.
EXIT_BRANCH = 15


def is_branch_name(name: str) -> bool:
    """Whether ``name`` is a branch name the job works with: a plain git name, not an option, a path upwards or a lock."""
    return (
        BRANCH.fullmatch(name) is not None
        and ".." not in name
        and not name.endswith((".lock", "/"))
    )


def exists_message(name: str) -> str:
    return f"The branch {name} already exists in the repository: the run creates its branch and does not change an existing one"


def default_message(name: str) -> str:
    return f"The branch {name} is the default branch of the repository: a run never pushes to it"


class StopError(Exception):
    """A step failed in a way that ends the job; ``code`` is the exit status."""

    def __init__(self, code: int, step: str, message: str) -> None:
        super().__init__(message)
        self.code, self.step, self.message = code, step, message


def say(mark: str, data: dict[str, Any]) -> None:
    sys.stdout.write(mark + json.dumps(data, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def step(name: str, ok: bool, started: float, **more: Any) -> None:
    say(
        STEP_MARK, {"step": name, "ok": ok, "seconds": round(time.monotonic() - started, 2), **more}
    )


def make_undumpable() -> bool:
    """``prctl(PR_SET_DUMPABLE, 0)``: the files of ``/proc/<pid>`` are then root's, and a child of the same user cannot read them."""
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        return bool(libc.prctl(4, 0, 0, 0, 0) == 0)  # PR_SET_DUMPABLE = 4
    except (OSError, AttributeError):
        return False


def base_environment() -> dict[str, str]:
    """What every step starts from: no variable of the job, only the few the tools need and the proxy the job was given, if any."""
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": HOME}
    env.update({name: os.environ[name] for name in PROXY_VARIABLES if name in os.environ})
    return env


def git_environment(order: dict[str, Any], token: str) -> dict[str, str]:
    """The environment of a git process that talks to the server: the token is here and in no other process."""
    env = base_environment()
    env.update(
        {
            "GIT_ASKPASS": str(order["git"]["askpass"]),
            "GIT_TOKEN": token,
            "GIT_USERNAME": str(order["git"].get("username") or "x-access-token"),
            # the helper answers for this host only (a redirect to another one gets nothing); empty: no check
            "GIT_TOKEN_HOST": str(order["git"].get("token_host") or ""),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            # a hook or a helper the repository brings must not run in a process that holds the token
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": "/dev/null",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": "",
        }
    )
    return env


def local_git_environment(order: dict[str, Any]) -> dict[str, str]:
    """git without the token (status, add, commit): the identity of the commit, no hooks."""
    env = base_environment()
    git = order["git"]
    name, email = (
        str(git.get("user_name") or "OpenArtifact"),
        str(git.get("user_email") or "agent@openartifact.invalid"),
    )
    env.update(
        {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": "/dev/null",
            "GIT_CONFIG_KEY_1": "core.fsmonitor",
            "GIT_CONFIG_VALUE_1": "false",
        }
    )
    return env


def run_git(
    arguments: list[str], env: dict[str, str], cwd: str, timeout: int = 600
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def check_order(order: Any) -> dict[str, Any]:
    if (
        not isinstance(order, dict)
        or order.get("version") != 1
        or not isinstance(order.get("cli"), dict)
    ):
        raise StopError(EXIT_ORDER, "order", "The order of the job cannot be read")
    cli = order["cli"]
    if (
        not isinstance(cli.get("argv"), list)
        or not cli["argv"]
        or not all(isinstance(a, str) for a in cli["argv"])
    ):
        raise StopError(EXIT_ORDER, "order", "The order names no command")
    probe = cli.get("version_argv")
    if probe is not None and (
        not isinstance(probe, list) or not probe or not all(isinstance(a, str) for a in probe)
    ):
        raise StopError(EXIT_ORDER, "order", "The order's version command is not usable")
    git = order.get("git")
    if git is not None:
        if not isinstance(git, dict) or not isinstance(git.get("askpass"), str):
            raise StopError(EXIT_ORDER, "order", "The order's git part is not usable")
        url, branch, base = (
            str(git.get("url", "")),
            str(git.get("branch", "")),
            str(git.get("base", "")),
        )
        if GIT_URL.fullmatch(url) is None or url.endswith("/"):
            raise StopError(
                EXIT_ORDER,
                "order",
                "The repository address is not a plain https address without credentials",
            )
        if not is_branch_name(branch):
            raise StopError(EXIT_ORDER, "order", "The branch name is not usable")
        if BRANCH.fullmatch(base) is None or branch == base:
            raise StopError(
                EXIT_ORDER, "order", "The run's branch must be a new one, never the base branch"
            )
    return order


def ask_remote(order: dict[str, Any], token: str) -> subprocess.CompletedProcess[str]:
    """The default branch of the remote and the run's branch there, in one ``ls-remote`` (the token is in this process only)."""
    git = order["git"]
    return run_git(
        ["ls-remote", "--symref", "--", git["url"], "HEAD", f"refs/heads/{git['branch']}"],
        git_environment(order, token), WORKSPACE,
    )  # fmt: skip


def read_remote(output: str, branch: str) -> tuple[str | None, bool]:
    """From the output of :func:`ask_remote`: the default branch of the remote (``None``: the server does not say) and whether ``branch`` is there."""
    default, exists = None, False
    for line in output.splitlines():
        what, _, name = line.partition("\t")
        if what.startswith("ref: refs/heads/") and name == "HEAD":
            default = what[len("ref: refs/heads/") :]
        elif name == f"refs/heads/{branch}":
            exists = True
    return default, exists


def look_at_remote(order: dict[str, Any], token: str) -> None:
    """Before the clone of a branch the user named: refuse the default branch of the remote and a name that is taken, so that the agent's
    work (and its tokens) is not spent on a push that cannot be made. The push has the last word (:func:`push`)."""
    git, started = order["git"], time.monotonic()
    done = ask_remote(order, token)
    if done.returncode != 0:
        step("clone", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The repository could not be cloned")
    default, exists = read_remote(done.stdout, git["branch"])
    if default is not None and git["branch"] == default:
        raise StopError(EXIT_BRANCH, "branch", default_message(default))
    if exists:
        raise StopError(EXIT_BRANCH, "branch", exists_message(git["branch"]))
    step("lookup", True, started, default_branch=default)


def clone(order: dict[str, Any], token: str) -> str:
    """Clone the repository into ``/workspace/repo`` and start the run's branch; the directory."""
    git, started = order["git"], time.monotonic()
    target = f"{WORKSPACE}/repo"
    env = git_environment(order, token)
    done = run_git(
        ["clone", "--quiet", "--depth", str(int(git.get("depth", 1))), "--single-branch", "--branch", git["base"], "--", git["url"], target],
        env, WORKSPACE,
    )  # fmt: skip
    if done.returncode != 0:
        step("clone", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The repository could not be cloned")
    branched = run_git(
        ["checkout", "--quiet", "-b", git["branch"]], local_git_environment(order), target
    )
    if branched.returncode != 0:
        step("clone", False, started, error=branched.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The run's branch could not be made")
    step("clone", True, started, branch=git["branch"])
    return target


def say_version(argv: list[str], env: dict[str, str], cwd: str) -> None:
    """Run the CLI's own ``--version`` (without the model key) and say its first line: a CLI whose events carry no version needs it."""
    started = time.monotonic()
    try:
        done = subprocess.run(
            argv, env=env, cwd=cwd, capture_output=True, text=True, timeout=30, check=False
        )
        text = (done.stdout.strip().splitlines() or [""])[0][:100]
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    step("version", bool(text), started, version=text or None)


def run_cli(order: dict[str, Any], key: str, cwd: str) -> tuple[int, str | None]:
    """Start the CLI; relay its output. The exit status, and its last JSON line of the type the order names."""
    cli, started = order["cli"], time.monotonic()
    command = cli["argv"]
    if not os.access(command[0], os.X_OK):
        step("cli", False, started, error="not_installed", command=command[0])
        raise StopError(EXIT_CLI_MISSING, "cli", "The CLI is not installed: install it first")
    env = {**base_environment(), **{str(k): str(v) for k, v in dict(cli.get("env") or {}).items()}}
    if cli.get("version_argv"):
        say_version(cli["version_argv"], env, cwd)  # before the key is put in the environment
    if key and cli.get("key_env"):
        env[str(cli["key_env"])] = key  # the one place the model key goes
    echo = (order.get("echo_last") or {}).get("type")
    last: str | None = None
    try:
        process = subprocess.Popen(
            command,
            env=env,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )
    except OSError as error:
        step("cli", False, started, error=type(error).__name__)
        raise StopError(EXIT_CLI_START, "cli", "The CLI could not be started") from None
    assert process.stdin is not None and process.stdout is not None
    try:
        process.stdin.write(str(cli.get("stdin") or ""))
        process.stdin.close()
    except BrokenPipeError:
        pass
    for line in process.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        if echo and line.startswith("{"):
            try:
                if json.loads(line).get("type") == echo:
                    last = line.strip()
            except ValueError:
                pass
    process.stdout.close()
    code = process.wait()
    step("cli", True, started, exit_code=code)
    return code, last


def shorten(line: str, drop: list[str], limit: int = LAST_LIMIT_BYTES) -> str:
    """The last JSON line without the keys the order drops and, if it is still longer than ``limit`` bytes, with a shorter ``result`` text."""
    try:
        data = json.loads(line)
    except ValueError:
        return json.dumps({"unparsed": line[: limit // 2]})
    for key in drop:
        data.pop(key, None)
    text = json.dumps(data, separators=(",", ":"))
    if len(text.encode()) > limit and isinstance(data.get("result"), str):
        room = max(200, limit - (len(text.encode()) - len(data["result"].encode())))
        data["result"] = data["result"].encode()[:room].decode(errors="ignore")
        data["result_truncated"] = True
        text = json.dumps(data, separators=(",", ":"))
    return text


def config_problem(repo: str, url: str) -> str | None:
    """Why the repository's configuration may not be used with the token; ``None`` when it is what a clone writes."""
    done = run_git(
        ["config", "--local", "--list"],
        base_environment() | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
        repo,
    )
    if done.returncode != 0:
        return "the configuration cannot be read"
    if Path(repo, ".git").is_file():
        return ".git is a file"
    for line in done.stdout.splitlines():
        key, _, value = line.partition("=")
        if CONFIG_ALLOWED.fullmatch(key) is None:
            return f"the setting {key[:60]} is not one a clone makes"
        if key == "remote.origin.url" and value != url:
            return "the remote's address was changed"
    return None


def push(order: dict[str, Any], token: str, repo: str) -> dict[str, Any]:
    """Commit what the CLI changed and push the run's branch; what to say of it (``OA-GIT``)."""
    git, started = order["git"], time.monotonic()
    result: dict[str, Any] = {
        "branch": git["branch"],
        "base": git["base"],
        "pushed": False,
        "created": False,
        "commit": None,
        "head": None,
        "changed_files": [],
        "diffstat": "",
    }
    local = local_git_environment(order)
    problem = config_problem(repo, git["url"])
    if problem:
        result["reason"] = f"refused to push: {problem}"
        step("push", False, started, error=result["reason"])
        return result
    status = run_git(["status", "--porcelain", "--untracked-files=all"], local, repo)
    files = [line[3:] for line in status.stdout.splitlines()]
    if not files:
        result["reason"] = "the agent changed nothing"
        step("push", True, started, skipped=True)
        return result
    result["changed_files"] = files[:50]
    run_git(["add", "-A"], local, repo)
    message = str(git.get("commit_message") or "Changes by an external coding agent")
    committed = run_git(["commit", "--quiet", "--no-verify", "-m", message], local, repo)
    if committed.returncode != 0:
        result["reason"] = "the commit failed: " + committed.stderr.strip()[-200:]
        step("push", False, started, error=result["reason"])
        return result
    result["commit"] = run_git(["rev-parse", "HEAD"], local, repo).stdout.strip()
    result["diffstat"] = run_git(["diff", "--stat", "HEAD~1", "HEAD"], local, repo).stdout.strip()[
        -1200:
    ]
    if git.get("push", True):
        # a branch the user named is created and never changed: the lease expects that the branch is not there (an empty expected value),
        # so the server refuses the push when it is, also where the run's commit would be a fast-forward of it
        lease = [f"--force-with-lease=refs/heads/{git['branch']}:"] if git.get("named") else []
        # the explicit address, not "origin": the configuration was checked above, and nothing in it can redirect the push
        sent = run_git(
            ["push", "--quiet", "--no-verify", *lease, "--", git["url"], f"HEAD:refs/heads/{git['branch']}"],
            git_environment(order, token), repo,
        )  # fmt: skip
        result["pushed"] = sent.returncode == 0
        if sent.returncode == 0:
            result["created"], result["head"] = True, result["commit"]
        elif git.get("named") and read_remote(ask_remote(order, token).stdout, git["branch"])[1]:
            result["reason"], result["exists"] = exists_message(git["branch"]), True
        else:
            result["reason"] = "the push failed: " + sent.stderr.strip()[-300:]
    step("push", result["pushed"], started)
    return result


def main() -> int:
    key = os.environ.pop(MODEL_KEY_VARIABLE, "")
    token = os.environ.pop(GIT_TOKEN_VARIABLE, "")
    undumpable = make_undumpable()
    try:
        order = check_order(json.loads(Path(ORDER_PATH).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        say(
            STEP_MARK,
            {"step": "order", "ok": False, "error": "The order of the job cannot be read"},
        )
        return EXIT_ORDER
    except StopError as stop:
        say(STEP_MARK, {"step": stop.step, "ok": False, "error": stop.message})
        return stop.code
    say(
        STEP_MARK,
        {
            "step": "start",
            "ok": True,
            "undumpable": undumpable,
            "git": order.get("git") is not None,
        },
    )
    repo = str(order["cli"].get("cwd") or WORKSPACE)
    git_result: dict[str, Any] | None = None
    last: str | None = None
    code = 0
    try:
        if order.get("git") is not None:
            if order["git"].get("named") and order["git"].get("push", True):
                look_at_remote(order, token)
            repo = clone(order, token)
        cli_status, last = run_cli(order, key, repo)
        if order.get("git") is not None:
            if cli_status == 0:
                git_result = push(order, token, repo)
                exists = git_result.pop(
                    "exists", False
                )  # the push was refused because the branch is there
                if (
                    order["git"].get("push", True)
                    and not git_result["pushed"]
                    and git_result.get("commit")
                ):
                    code = EXIT_BRANCH if exists else EXIT_PUSH
            else:
                git_result = {
                    "branch": order["git"]["branch"],
                    "pushed": False,
                    "reason": f"the CLI ended with status {cli_status}; nothing was pushed",
                }
    except StopError as stop:
        say(STEP_MARK, {"step": stop.step, "ok": False, "error": stop.message})
        if stop.code == EXIT_BRANCH:
            # the branch is refused: say which and why where the result of a run is read
            reason = {"branch": order["git"]["branch"], "pushed": False, "reason": stop.message}
            say(GIT_MARK, reason)
        return stop.code
    except subprocess.TimeoutExpired:
        say(STEP_MARK, {"step": "git", "ok": False, "error": "a git step took too long"})
        return EXIT_PUSH
    # the very last lines, so that they are in the tail the runner always keeps: what was pushed, then the CLI's last line
    if git_result is not None:
        files = git_result.get("changed_files") or []
        while (
            files and len(json.dumps(git_result, separators=(",", ":")).encode()) > GIT_LIMIT_BYTES
        ):
            files.pop()
            git_result["changed_files_truncated"] = True
        say(GIT_MARK, git_result)
    if last is not None:
        echo = order.get("echo_last") or {}
        limit = echo.get("limit_bytes")
        limit = (
            limit
            if isinstance(limit, int)
            and not isinstance(limit, bool)
            and 0 < limit <= LAST_MOST_BYTES
            else LAST_LIMIT_BYTES
        )
        sys.stdout.write(
            LAST_MARK + shorten(last, [str(k) for k in echo.get("drop") or []], limit) + "\n"
        )
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
