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

Steps (each prints one ``OA-STEP`` line): clone the repository (when the order has one) and work on a branch; run the CLI with the
prompt on its standard input and relay its standard output line by line; commit and push the branch (only when the CLI ended with
status 0 and the order asks for it). The name of the branch is made by the engine (a new branch, pushed as it is), or named by the user
(``git.named``, ADR-183): then the job looks at the remote first (the default branch, and whether the branch is there). A branch that is there
is cloned and continued; one that is not is made from the base branch (``git.missing`` ``create``) or stops the job (``fail``). The default
branch is refused. The push of a named branch can only add to what the run started from: it expects the branch where the clone found it (an
empty expected value for a branch the run made), and it is not made at all unless the commit to push descends from the commit the run
started from, so a CLI that rewrote the history cannot overwrite anything. Nothing is ever forced.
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
#: The branch is refused: the default branch, a missing branch of a step set to fail, a branch that changed while the agent worked, a history the
#: CLI rewrote; the reason is in ``OA-GIT``.
EXIT_BRANCH = 15
#: What to do with a named branch that is not in the repository: make it from the base branch, or stop (``git.missing``).
MISSING_CHOICES = ("create", "fail")


def is_branch_name(name: str) -> bool:
    """Whether ``name`` is a branch name the job works with: a plain git name, not an option, a path upwards or a lock."""
    return (
        BRANCH.fullmatch(name) is not None
        and ".." not in name
        and not name.endswith((".lock", "/"))
    )


def default_message(name: str) -> str:
    return f"The branch {name} is the default branch of the repository: a run never pushes to it"


def missing_message(name: str) -> str:
    return f"The branch {name} does not exist in the repository, and the step is set to fail when it does not"


def appeared_message(name: str) -> str:
    return f"The branch {name} was created in the repository while the agent worked: nothing was pushed, so that nothing is overwritten"


def changed_message(name: str) -> str:
    return f"The branch {name} changed in the repository while the agent worked (a push or a deletion): nothing was pushed, so that nothing is overwritten"


def rewritten_message(name: str) -> str:
    return f"The agent changed the history of the branch {name} (a reset, a rebase or an amend of earlier commits): nothing was pushed, so that no earlier commit is lost"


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
            raise StopError(EXIT_ORDER, "order", "The run's branch is never the base branch")
        if git.get("missing", "create") not in MISSING_CHOICES:
            raise StopError(
                EXIT_ORDER, "order", "The setting If the branch does not exist is create or fail"
            )
    return order


def ask_remote(order: dict[str, Any], token: str) -> subprocess.CompletedProcess[str]:
    """The default branch of the remote and the run's branch there, in one ``ls-remote`` (the token is in this process only)."""
    git = order["git"]
    return run_git(
        ["ls-remote", "--symref", "--", git["url"], "HEAD", f"refs/heads/{git['branch']}"],
        git_environment(order, token), WORKSPACE,
    )  # fmt: skip


def read_remote(output: str, branch: str) -> tuple[str | None, str | None]:
    """From the output of :func:`ask_remote`: the default branch of the remote (``None``: the server does not say) and the commit ``branch`` is at
    (``None``: it is not there)."""
    default, tip = None, None
    for line in output.splitlines():
        what, _, name = line.partition("\t")
        if what.startswith("ref: refs/heads/") and name == "HEAD":
            default = what[len("ref: refs/heads/") :]
        elif name == f"refs/heads/{branch}":
            tip = what
    return default, tip


def look_at_remote(order: dict[str, Any], token: str) -> bool:
    """Before the clone of a branch the user named: refuse the default branch of the remote, and, where the step is set to fail, a branch that is
    not there, so that the agent's work (and its tokens) is not spent on a push that cannot be made. Whether the branch is there. The push has
    the last word (:func:`push`)."""
    git, started = order["git"], time.monotonic()
    done = ask_remote(order, token)
    if done.returncode != 0:
        step("clone", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The repository could not be cloned")
    default, tip = read_remote(done.stdout, git["branch"])
    if default is not None and git["branch"] == default:
        raise StopError(EXIT_BRANCH, "branch", default_message(default))
    if tip is None and git.get("missing", "create") == "fail":
        raise StopError(EXIT_BRANCH, "branch", missing_message(git["branch"]))
    step("lookup", True, started, default_branch=default, exists=tip is not None)
    return tip is not None


def clone(order: dict[str, Any], token: str, exists: bool = False) -> tuple[str, str]:
    """Clone the repository into ``/workspace/repo`` and be on the run's branch: the branch itself when it exists (the run continues it), else a
    new one made from the base branch. The directory, and the commit the run started from (what the clone checked out, which is not necessarily
    what the look at the remote saw: the push expects this one)."""
    git, started = order["git"], time.monotonic()
    target = f"{WORKSPACE}/repo"
    env = git_environment(order, token)
    done = run_git(
        ["clone", "--quiet", "--depth", str(int(git.get("depth", 1))), "--single-branch", "--branch", git["branch"] if exists else git["base"], "--", git["url"], target],
        env, WORKSPACE,
    )  # fmt: skip
    if done.returncode != 0:
        step("clone", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The repository could not be cloned")
    local = local_git_environment(order)
    if not exists:
        branched = run_git(["checkout", "--quiet", "-b", git["branch"]], local, target)
        if branched.returncode != 0:
            step("clone", False, started, error=branched.stderr.strip()[-500:])
            raise StopError(EXIT_CLONE, "clone", "The run's branch could not be made")
    head = run_git(["rev-parse", "HEAD"], local, target)
    if head.returncode != 0:
        step("clone", False, started, error=head.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The commit the run starts from could not be read")
    step("clone", True, started, branch=git["branch"], continued=exists)
    return target, head.stdout.strip()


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


def push(
    order: dict[str, Any], token: str, repo: str, started_from: str, continued: bool
) -> dict[str, Any]:
    """Commit what the CLI changed and push the run's branch; what to say of it (``OA-GIT``). ``started_from`` is the commit the run started from,
    ``continued`` whether the branch was there (else the run made it). A branch the user named is pushed so that the push can only add to what the
    run started from; a refusal of that kind is said with ``refused`` (the job then ends with :data:`EXIT_BRANCH`)."""
    git, started = order["git"], time.monotonic()
    named = bool(git.get("named"))
    result: dict[str, Any] = {
        "branch": git["branch"],
        "base": git["base"],
        "pushed": False,
        "created": False,
        "commit": None,
        "head": None,
        "started_from": started_from,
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
    moved = named and run_git(["rev-parse", "HEAD"], local, repo).stdout.strip() != started_from
    if (
        not files and not moved
    ):  # (a CLI that committed its own work on a branch the user named has something to push)
        result["reason"] = "the agent changed nothing"
        step("push", True, started, skipped=True)
        return result
    result["changed_files"] = files[:50]
    if files:
        run_git(["add", "-A"], local, repo)
        message = str(git.get("commit_message") or "Changes by an external coding agent")
        committed = run_git(["commit", "--quiet", "--no-verify", "-m", message], local, repo)
        if committed.returncode != 0:
            result["reason"] = "the commit failed: " + committed.stderr.strip()[-200:]
            step("push", False, started, error=result["reason"])
            return result
    result["commit"] = run_git(["rev-parse", "HEAD"], local, repo).stdout.strip()
    result["diffstat"] = run_git(
        ["diff", "--stat", started_from, "HEAD"], local, repo
    ).stdout.strip()[-1200:]
    if not git.get("push", True):
        step("push", False, started)
        return result
    if named:
        # only the commits on top of what the run started from may be pushed: with the expected value below a rewritten history would pass the
        # lease (the branch is where the clone found it), so it is refused here, before anything is sent
        descends = run_git(["merge-base", "--is-ancestor", started_from, "HEAD"], local, repo)
        if descends.returncode != 0:
            result["reason"], result["refused"] = rewritten_message(git["branch"]), True
            step("push", False, started, error=result["reason"])
            return result
    # a branch the user named is pushed with an expected value (a compare and swap): the branch is where the clone found it, or, for one the run
    # made, not there at all (an empty value), so the server refuses the push when somebody else changed it, also where the run's commit would be
    # a fast-forward of it. The reference is never forced: no ``--force``, no ``+``. A run without a name of the user pushes as it always did.
    lease = (
        [f"--force-with-lease=refs/heads/{git['branch']}:{started_from if continued else ''}"]
        if named
        else []
    )
    # the explicit address, not "origin": the configuration was checked above, and nothing in it can redirect the push
    sent = run_git(
        ["push", "--quiet", "--no-verify", *lease, "--", git["url"], f"HEAD:refs/heads/{git['branch']}"],
        git_environment(order, token), repo,
    )  # fmt: skip
    result["pushed"] = sent.returncode == 0
    if sent.returncode == 0:
        result["created"], result["head"] = not continued, result["commit"]
    else:
        result["reason"] = "the push failed: " + sent.stderr.strip()[-300:]
        if named:
            refusal = why_refused(order, token, continued, started_from)
            if refusal:
                result["reason"], result["refused"] = refusal, True
    step("push", result["pushed"], started)
    return result


def why_refused(
    order: dict[str, Any], token: str, continued: bool, started_from: str
) -> str | None:
    """After a push that was not accepted: whether it was because the branch is not as the run found it (somebody changed or deleted the branch it
    continued, or made the branch it was making); the reason, or ``None`` when that is not what happened (the remote cannot be asked, or the branch is
    as it was and the push failed for another reason)."""
    name = order["git"]["branch"]
    asked = ask_remote(order, token)
    if asked.returncode != 0:
        return None
    tip = read_remote(asked.stdout, name)[1]
    if not continued:
        return appeared_message(name) if tip is not None else None
    return changed_message(name) if tip != started_from else None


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
    exists, started_from = (
        False,
        "",
    )  # whether the branch was there, and the commit the run started from
    try:
        if order.get("git") is not None:
            # a branch the user named is looked up first, whether the run pushes or not: a run that only reads the branch has to work on it too
            exists = look_at_remote(order, token) if order["git"].get("named") else False
            repo, started_from = clone(order, token, exists)
        cli_status, last = run_cli(order, key, repo)
        if order.get("git") is not None:
            if cli_status == 0:
                git_result = push(order, token, repo, started_from, exists)
                refused = git_result.pop(
                    "refused", False
                )  # the branch is not as the run found it, or the history was rewritten
                if refused:
                    code = EXIT_BRANCH
                elif (
                    order["git"].get("push", True)
                    and not git_result["pushed"]
                    and git_result.get("commit")
                ):
                    code = EXIT_PUSH
            else:
                git_result = {
                    "branch": order["git"]["branch"],
                    "pushed": False,
                    "started_from": started_from,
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
