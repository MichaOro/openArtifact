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
A run may have a **target** (ADR-183): the branch its work goes back to. Then the clone has the whole history (a shallow clone cannot show a difference
or merge) and the target is fetched into ``origin/TARGET`` by the explicit address, with the token in that process only, so that the agent can read
``git diff origin/TARGET...HEAD``. The target is only read: the one reference the job pushes is the run's own branch. The result says how the branch
stands to the target as it was fetched (``target_head``, ``target_contained``, ``ahead``, ``behind``). A branch the operator protects is refused like
the default branch of the remote.
With ``git.bring_in`` the job **merges the target into the working branch before the CLI starts** (``git merge``, in a clean configuration: no hook, no
editor, no merge driver or filter, no token). A clean merge is committed by git; a conflicted one is left in progress, and the CLI resolves it as the
user's prompt says (nothing is added to the prompt). After the CLI the job checks that no merge is in progress and no conflict marker is left in a file
that was in conflict; else NOTHING is committed or pushed, the job ends with :data:`EXIT_MERGE` and ``OA-GIT`` says which files conflict.
A run may use the **relay** of the application for its model calls (ADR-184): then the order has the block ``relay``, the runner has mounted the relay's
volume read-only at :data:`RELAY_MOUNT`, and this script starts, **before the clone and the CLI**, a small thread (:class:`RelayBridge`) that listens on
``127.0.0.1:PORT`` and copies bytes both ways between each connection and the relay's Unix socket. It understands no HTTP, so a stream is a stream; it
ends with the job. A socket that cannot be reached ends the job at once with :data:`EXIT_RELAY` and a sentence, before anything is cloned or started. The
bridge carries no token and no key: what the CLI sends through it is its own request.
Last, ``OA-GIT`` (what was pushed) and ``OA-LAST`` (the last JSON line of the CLI whose ``type``
the order names, shortened to fit the runner's tail) are printed. The *meaning* of the CLI's output is the adapter's, never this script's.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import threading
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
#: The lines git writes where a merge conflicts: the start and the end of a hunk (a ``=======`` line alone is too common in a text to count).
CONFLICT_MARKER = re.compile(rb"^(?:<{7}|>{7})(?: |\r?$)", re.MULTILINE)
#: The most of a file the check for markers reads, and the most conflicting paths ``OA-GIT`` names.
MARKER_SCAN_BYTES = 8 * 1024 * 1024
CONFLICT_PATHS = 50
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
#: Where the runner mounts the relay's volume in the job (``runtime.protocol.RELAY_MOUNT``: this script imports nothing of the application, and a test
#: holds the two together), and what a file of that directory may be called.
RELAY_MOUNT = "/relay"
RELAY_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
#: The bridge listens on the job's own loopback: only the job's processes reach it. The most it reads or writes at once, and how long it waits for the socket.
RELAY_HOST = "127.0.0.1"
RELAY_CHUNK_BYTES = 64 * 1024
RELAY_CONNECT_SECONDS = 10
#: The branch is refused: the default branch, a missing branch of a step set to fail, a branch that changed while the agent worked, a history the
#: CLI rewrote; the reason is in ``OA-GIT``.
EXIT_BRANCH = 15
#: The target could not be brought in, or the merge was left unresolved by the CLI: nothing is pushed; the files and the reason are in ``OA-GIT``.
EXIT_MERGE = 16
#: What to do with a named branch that is not in the repository: make it from the base branch, or stop (``git.missing``).
MISSING_CHOICES = ("create", "fail")
#: The relay's socket cannot be reached, or the bridge cannot listen: nothing was cloned and the CLI was not started (ADR-184).
EXIT_RELAY = 17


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


def protected_message(name: str) -> str:
    return f"The branch {name} is protected by the operator (OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES): a run never pushes to it"


def target_missing_message(name: str) -> str:
    return f"The target {name} does not exist in the repository: the run has nothing to compare with or to bring in"


def merge_failed_message(target: str, branch: str, why: str) -> str:
    return f"The target {target} could not be merged into the branch {branch}: {why}"


def unresolved_message(target: str, branch: str, files: list[str]) -> str:
    names = ", ".join(name[:100] for name in files[:5]) + (
        f" and {len(files) - 5} more" if len(files) > 5 else ""
    )
    return f"The merge of the target {target} into the branch {branch} is not resolved ({names}): nothing was pushed, so that no conflict is sent"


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


def merge_environment(order: dict[str, Any]) -> dict[str, str]:
    """git for a merge: the local environment (no token, the job's identity, no hooks, no fsmonitor) and nothing that could start a program or ask
    a person: no editor, no signature, no attributes of the system or the user, no configuration of the system or the user. A merge driver or a
    filter can only come from a configuration, and :func:`merge_in` has found the repository's own to be what a clone writes."""
    env = local_git_environment(order)
    extra = {
        "commit.gpgsign": "false",
        "merge.verifySignatures": "false",
        "core.attributesFile": "/dev/null",
    }
    count = int(env["GIT_CONFIG_COUNT"])
    for key, value in extra.items():
        env[f"GIT_CONFIG_KEY_{count}"], env[f"GIT_CONFIG_VALUE_{count}"] = key, value
        count += 1
    env.update(
        {
            "GIT_CONFIG_COUNT": str(count),
            "GIT_EDITOR": "true",
            "GIT_MERGE_AUTOEDIT": "no",
            "GIT_ATTR_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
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


def check_relay(relay: Any) -> None:
    """The block ``relay`` of an order (``None``: the run does not use the relay): a port a job may listen on and a file of the relay's directory, nothing else."""
    if relay is None:
        return
    if not isinstance(relay, dict) or set(relay) != {"port", "socket"}:
        raise StopError(EXIT_ORDER, "order", "The order's relay part is not usable")
    port, path = relay["port"], relay["socket"]
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        raise StopError(
            EXIT_ORDER, "order", "The relay's port is not one a job may listen on (1024 to 65535)"
        )
    name = path[len(RELAY_MOUNT) + 1 :] if isinstance(path, str) else ""
    if (
        not isinstance(path, str)
        or not path.startswith(RELAY_MOUNT + "/")
        or RELAY_FILE.fullmatch(name) is None
    ):
        raise StopError(
            EXIT_ORDER, "order", f"The relay's socket is not a file of the directory {RELAY_MOUNT}"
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
    check_relay(order.get("relay"))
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
        target = git.get("target")
        if target not in (None, "") and not (isinstance(target, str) and is_branch_name(target)):
            raise StopError(EXIT_ORDER, "order", "The target name is not usable")
        if target == branch:
            raise StopError(EXIT_ORDER, "order", "The run's target is never the run's own branch")
        bring_in = git.get("bring_in", False)
        if not isinstance(bring_in, bool):
            raise StopError(
                EXIT_ORDER, "order", "The setting Bring in the target first is on or off"
            )
        if bring_in and not (target and git.get("named") and git.get("push", True)):
            raise StopError(
                EXIT_ORDER,
                "order",
                "Bring in the target first needs a target, a branch with a name and a run that pushes",
            )
        protected = git.get("protected", [])
        if not isinstance(protected, list) or not all(
            isinstance(name, str) and is_branch_name(name) for name in protected
        ):
            raise StopError(
                EXIT_ORDER, "order", "The order's protected branch names are not usable"
            )
    return order


def ask_remote(order: dict[str, Any], token: str) -> subprocess.CompletedProcess[str]:
    """The default branch of the remote, the run's branch there and the target, in one ``ls-remote`` (the token is in this process only)."""
    git = order["git"]
    names = [git["branch"], *([git["target"]] if git.get("target") else [])]
    return run_git(
        ["ls-remote", "--symref", "--", git["url"], "HEAD", *[f"refs/heads/{n}" for n in names]],
        git_environment(order, token), WORKSPACE,
    )  # fmt: skip


def read_tip(output: str, name: str) -> str | None:
    """From the output of :func:`ask_remote`: the commit the branch ``name`` is at (``None``: it is not there)."""
    for line in output.splitlines():
        what, _, ref = line.partition("\t")
        if ref == f"refs/heads/{name}":
            return what
    return None


def read_remote(output: str, branch: str) -> tuple[str | None, str | None]:
    """From the output of :func:`ask_remote`: the default branch of the remote (``None``: the server does not say) and the commit ``branch`` is at
    (``None``: it is not there)."""
    default = None
    for line in output.splitlines():
        what, _, name = line.partition("\t")
        if what.startswith("ref: refs/heads/") and name == "HEAD":
            default = what[len("ref: refs/heads/") :]
    return default, read_tip(output, branch)


def look_at_remote(order: dict[str, Any], token: str) -> bool:
    """Before the clone of a branch the user named, or of a run with a target: refuse a name the operator protects and the default branch of the remote,
    and, where the step is set to fail, a branch that is not there; refuse a target that is not there. Everything is said before the agent's work (and its
    tokens) is spent on a push that cannot be made. Whether the branch is there. The push has the last word (:func:`push`)."""
    git, started = order["git"], time.monotonic()
    named = bool(git.get("named"))
    if named and git["branch"] in git.get("protected", []):
        raise StopError(EXIT_BRANCH, "branch", protected_message(git["branch"]))
    done = ask_remote(order, token)
    if done.returncode != 0:
        step("clone", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "clone", "The repository could not be cloned")
    default, tip = read_remote(done.stdout, git["branch"])
    if named and default is not None and git["branch"] == default:
        raise StopError(EXIT_BRANCH, "branch", default_message(default))
    if named and tip is None and git.get("missing", "create") == "fail":
        raise StopError(EXIT_BRANCH, "branch", missing_message(git["branch"]))
    if git.get("target") and read_tip(done.stdout, git["target"]) is None:
        raise StopError(EXIT_BRANCH, "branch", target_missing_message(git["target"]))
    step("lookup", True, started, default_branch=default, exists=named and tip is not None)
    return named and tip is not None


def clone(order: dict[str, Any], token: str, exists: bool = False) -> tuple[str, str]:
    """Clone the repository into ``/workspace/repo`` and be on the run's branch: the branch itself when it exists (the run continues it), else a
    new one made from the base branch. The directory, and the commit the run started from (what the clone checked out, which is not necessarily
    what the look at the remote saw: the push expects this one)."""
    git, started = order["git"], time.monotonic()
    target = f"{WORKSPACE}/repo"
    env = git_environment(order, token)
    # a run with a target has the whole history (without it neither the difference nor a merge can be made, ADR-183 3.8); the others have depth 1
    depth = [] if git.get("target") else ["--depth", str(int(git.get("depth", 1)))]
    done = run_git(
        ["clone", "--quiet", *depth, "--single-branch", "--branch", git["branch"] if exists else git["base"], "--", git["url"], target],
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


def fetch_target(order: dict[str, Any], token: str, repo: str) -> str:
    """Fetch the target into ``origin/TARGET`` of the clone, by the explicit address (nothing in the clone's configuration can redirect it; the token is in
    this process only). The commit the target was at: what the step says it held, whatever the CLI does to the reference afterwards."""
    git, started = order["git"], time.monotonic()
    name = git["target"]
    done = run_git(
        ["fetch", "--quiet", "--no-tags", "--", git["url"], f"refs/heads/{name}:refs/remotes/origin/{name}"],
        git_environment(order, token), repo,
    )  # fmt: skip
    head = (
        run_git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}^{{commit}}"], local_git_environment(order), repo)
        if done.returncode == 0
        else done
    )  # fmt: skip
    if done.returncode != 0 or head.returncode != 0:
        step("fetch", False, started, error=done.stderr.strip()[-500:])
        raise StopError(EXIT_CLONE, "fetch", "The target could not be fetched")
    step("fetch", True, started, target=name)
    return head.stdout.strip()


def target_facts(order: dict[str, Any], repo: str, target_head: str, tip: str) -> dict[str, Any]:
    """How the branch at ``tip`` stands to the target as it was fetched (``target_head``): whether it contains it, and how many commits the target has
    that it lacks (``behind``) and it has that the target lacks (``ahead``). A value git could not give is ``None``."""
    local = local_git_environment(order)
    facts: dict[str, Any] = {"target_contained": None, "behind": None, "ahead": None}
    contained = run_git(["merge-base", "--is-ancestor", target_head, tip], local, repo).returncode
    if contained in (0, 1):
        facts["target_contained"] = contained == 0
    counts = run_git(["rev-list", "--left-right", "--count", f"{target_head}...{tip}"], local, repo)
    numbers = counts.stdout.split()
    if counts.returncode == 0 and len(numbers) == 2 and all(n.isdigit() for n in numbers):
        facts["behind"], facts["ahead"] = int(numbers[0]), int(numbers[1])
    return facts


def unmerged_files(repo: str, env: dict[str, str]) -> list[str]:
    """The paths the index holds unmerged (a conflict git has not been told is resolved), sorted."""
    done = run_git(["diff", "--name-only", "--diff-filter=U", "-z"], env, repo)
    return (
        sorted({name for name in done.stdout.split("\0") if name}) if done.returncode == 0 else []
    )


def merge_in_progress(repo: str, env: dict[str, str]) -> bool:
    return run_git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], env, repo).returncode == 0


def has_markers(repo: str, name: str) -> bool:
    """Whether the file ``name`` of the working copy still holds a start or an end marker of a conflict hunk as git writes it (``=======`` alone is too
    common in a text to count). A file that is gone, is no plain file (a link is not followed) or cannot be read has none."""
    path = os.path.join(repo, name)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
        with open(path, "rb") as handle:
            data = handle.read(MARKER_SCAN_BYTES)
    except OSError:
        return False
    return CONFLICT_MARKER.search(data) is not None


def files_in_conflict(repo: str, env: dict[str, str], were: list[str]) -> list[str]:
    """What is still in conflict: the paths the index holds unmerged, and the files that were in conflict (``were``) with a conflict hunk still in them."""
    return sorted(
        set(unmerged_files(repo, env)) | {name for name in were if has_markers(repo, name)}
    )


def merge_in(
    order: dict[str, Any], repo: str, started_from: str, target_head: str
) -> dict[str, Any]:
    """Merge the target, as it was fetched, into the branch before the CLI starts: ``{"outcome": "up_to_date" | "merged" | "conflicts", "conflicts": [...]}``.
    A merge that conflicts is left in progress for the CLI. A merge that cannot be made at all (the histories are unrelated, the configuration is not a
    clone's own) stops the job: :class:`StopError` with :data:`EXIT_MERGE`, nothing is pushed and no model is asked."""
    git, started = order["git"], time.monotonic()
    # a merge driver or a filter exists only if a configuration names it: what a clone writes names none, so anything else is a reason not to merge
    problem = config_problem(repo, git["url"])
    if problem:
        raise StopError(
            EXIT_MERGE, "merge", merge_failed_message(git["target"], git["branch"], problem)
        )
    env = merge_environment(order)
    done = run_git(
        ["merge", "--no-edit", "--no-verify", "--no-gpg-sign", "--quiet", "-m", f"Merge branch '{git['target']}' into {git['branch']}", target_head],
        env, repo,
    )  # fmt: skip
    if done.returncode == 0:
        head = run_git(["rev-parse", "HEAD"], env, repo).stdout.strip()
        outcome = "up_to_date" if head == started_from else "merged"
        step("merge", True, started, outcome=outcome)
        return {"outcome": outcome, "conflicts": []}
    files = unmerged_files(repo, env) if merge_in_progress(repo, env) else []
    if not files:
        lines = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise StopError(
            EXIT_MERGE,
            "merge",
            merge_failed_message(
                git["target"], git["branch"], (lines[-1] if lines else "git gave no reason")[:200]
            ),
        )
    step("merge", True, started, outcome="conflicts", files=len(files))
    return {"outcome": "conflicts", "conflicts": files}


def put_conflicts(result: dict[str, Any], files: list[str]) -> None:
    """Say which files conflict: at most :data:`CONFLICT_PATHS`, and that the list was cut when it was."""
    result["conflicts"] = files[:CONFLICT_PATHS]
    if len(files) > CONFLICT_PATHS:
        result["conflicts_truncated"] = True


def settle_merge(
    order: dict[str, Any],
    repo: str,
    merging: dict[str, Any],
    result: dict[str, Any],
    started: float,
) -> bool:
    """After the CLI: what is left of the merge the job started. ``True`` when it is **not resolved**: a path of the index is still unmerged, or a file
    that was in conflict still holds a marker. Then nothing is committed or pushed; ``result`` says which files and why. A merge the CLI resolved but
    did not conclude (everything staged, ``MERGE_HEAD`` still there) is concluded here with git's own message, so that the commit has both parents."""
    git = order["git"]
    env = merge_environment(order)
    were = merging["conflicts"]
    left = files_in_conflict(repo, env, were)
    if left:
        result["merged"], result["reason"] = (
            "conflicts_left",
            unresolved_message(git["target"], git["branch"], left),
        )
        put_conflicts(result, left)
        step("merge", False, started, files=len(left), error="the merge is not resolved")
        return True
    if merge_in_progress(repo, env):
        done = run_git(
            ["commit", "--quiet", "--no-edit", "--cleanup=strip", "--no-verify", "--no-gpg-sign"],
            env,
            repo,
        )
        if done.returncode != 0:
            lines = done.stderr.strip().splitlines()
            why = (
                "the merge could not be concluded: "
                + (lines[-1] if lines else "git gave no reason")[:200]
            )
            result["merged"] = "conflicts_left"
            put_conflicts(result, were)
            result["reason"] = merge_failed_message(git["target"], git["branch"], why)
            step("merge", False, started, error=why)
            return True
    return False


class RelayBridge:
    """The way from the job to the relay (ADR-184, section 5.4): a thread that listens on ``host:port`` and copies bytes both ways between each accepted
    connection and a new connection to the Unix socket ``socket_path``. It understands no HTTP: nothing is held back until a message is whole and
    nothing is changed, so a stream arrives as it is sent; a half-close (``FIN``) is passed on and the other direction goes on. Many connections are served at once, by
    one thread (the job's process limit counts threads). A daemon thread: it ends with the job, and :meth:`stop` ends it sooner.

    Whatever goes wrong with one connection ends that connection only. A connection to the socket that cannot be made is counted (``failed``, ``problem``) and
    said once on stderr; the client's connection is closed, which is all a byte pipe can tell it."""

    def __init__(self, port: int, socket_path: str, host: str = RELAY_HOST) -> None:
        self.host, self.port, self.socket_path = host, port, socket_path
        self.connections = 0
        self.failed = 0
        self.problem: str | None = None
        self.started = time.monotonic()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._start_error: OSError | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    def start(self) -> None:
        """Listen. Returns when the port is taken, so that the CLI can be started after it; :class:`OSError` when it cannot be."""
        self._thread = threading.Thread(target=self._run, name="relay-bridge", daemon=True)
        self._thread.start()
        if not self._ready.wait(RELAY_CONNECT_SECONDS):
            raise OSError("the bridge did not start in time")
        if self._start_error is not None:
            self._thread.join(5)  # (it ends by itself: nothing is left running when this raises)
            raise self._start_error

    def stop(self) -> None:
        """End the bridge: the port is released and every connection closed. The thread is joined for a moment; it is a daemon either way."""
        loop = self._loop
        if loop is not None:
            with contextlib.suppress(RuntimeError):  # (the loop is closed: it has ended already)
                loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(5)

    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            try:
                server = loop.run_until_complete(
                    asyncio.start_server(self._serve, self.host, self.port)
                )
            except OSError as error:
                self._start_error = error
                return
            else:
                self.port = int(server.sockets[0].getsockname()[1])  # (a test asks for port 0)
            finally:
                self._ready.set()
            loop.run_forever()
            loop.run_until_complete(self._close(server))
        finally:
            loop.close()

    async def _close(self, server: asyncio.Server) -> None:
        """After :meth:`stop`: no new connection, every open one closed, every task ended, and the transports given the turn they need to close their sockets."""
        server.close()
        for writer in list(self._writers):
            writer.close()
        mine = asyncio.current_task()
        tasks = [task for task in asyncio.all_tasks() if task is not mine]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.sleep(0)

    def _fail(self, message: str) -> None:
        self.failed += 1
        if self.problem is None:
            self.problem = message
            sys.stderr.write(f"relay bridge: {message}\n")
            sys.stderr.flush()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._writers.add(writer)
        upstream: asyncio.StreamWriter | None = None
        try:
            try:
                up_reader, up_writer = await asyncio.wait_for(
                    asyncio.open_unix_connection(self.socket_path), RELAY_CONNECT_SECONDS
                )
            except (OSError, TimeoutError) as error:
                self._fail(
                    f"the relay's socket {self.socket_path} cannot be reached ({type(error).__name__})"
                )
                return
            upstream = up_writer
            self._writers.add(upstream)
            tasks = [
                asyncio.ensure_future(self._copy(reader, up_writer)),
                asyncio.ensure_future(self._copy(up_reader, writer)),
            ]
            try:
                # both directions end normally (each passed its end of the stream on), or one breaks and takes the other with it
                await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            finally:
                for task in tasks:
                    task.cancel()
                for task in tasks:
                    if task.done() and not task.cancelled():
                        task.exception()  # a reset is a connection that ended, not a failure of the bridge
        finally:
            for each in (writer, upstream):
                if each is not None:
                    each.close()
                    self._writers.discard(each)

    @staticmethod
    async def _copy(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
        while True:
            data = await source.read(RELAY_CHUNK_BYTES)
            if not data:
                break
            sink.write(data)
            await sink.drain()
        if sink.can_write_eof():
            sink.write_eof()  # the half-close is passed on; what comes the other way still does


def relay_problem(error: OSError, path: str) -> str:
    """Why the socket at ``path`` cannot be used, in a sentence (what the operator can act on)."""
    if isinstance(error, FileNotFoundError):
        return f"there is no socket at {path}: the relay's volume is not mounted, or the application's relay is not running"
    if isinstance(error, ConnectionRefusedError):
        return f"nothing listens on the socket {path}: the application's relay is not running"
    if isinstance(error, PermissionError):
        return f"this job's user may not use the socket {path}"
    return f"the socket {path} cannot be reached ({type(error).__name__})"


def start_relay(order: dict[str, Any]) -> RelayBridge | None:
    """Start the bridge of an order that has the block ``relay`` (``None``: it has none). One connection to the socket is made first and closed again:
    a relay that is not there ends the job here, before the clone and the CLI, with a sentence that says what is missing (:class:`StopError`)."""
    relay = order.get("relay")
    if relay is None:
        return None
    path = str(relay["socket"])
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(RELAY_CONNECT_SECONDS)
            probe.connect(path)
    except OSError as error:
        raise StopError(
            EXIT_RELAY, "relay", f"The relay is not reachable: {relay_problem(error, path)}"
        ) from None
    bridge = RelayBridge(int(relay["port"]), path)
    try:
        bridge.start()
    except OSError as error:
        raise StopError(
            EXIT_RELAY,
            "relay",
            f"The relay's bridge cannot listen on {RELAY_HOST}:{bridge.port} ({type(error).__name__})",
        ) from None
    return bridge


def finish_relay(bridge: RelayBridge) -> None:
    """End the bridge and say what it did: how many connections it served and how many of them could not reach the socket."""
    bridge.stop()
    more: dict[str, Any] = {"connections": bridge.connections, "failed": bridge.failed}
    if bridge.problem is not None:
        more["error"] = bridge.problem
    step("relay", bridge.failed == 0, bridge.started, **more)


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
    order: dict[str, Any],
    token: str,
    repo: str,
    started_from: str,
    continued: bool,
    target_head: str | None = None,
    merging: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Commit what the CLI changed and push the run's branch; what to say of it (``OA-GIT``). ``started_from`` is the commit the run started from,
    ``continued`` whether the branch was there (else the run made it). A branch the user named is pushed so that the push can only add to what the
    run started from; a refusal of that kind is said with ``refused`` (the job then ends with :data:`EXIT_BRANCH`). ``target_head``: the commit the
    target was at when it was fetched (a run with a target); the result then says how the branch stands to it. ``merging``: what :func:`merge_in` did
    before the CLI (a run that brings the target in); the result then says how the merge ended, and a merge that is not resolved is not committed or
    pushed (``unresolved`` in the result: the job ends with :data:`EXIT_MERGE`)."""
    git, started = order["git"], time.monotonic()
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
    if target_head:
        result.update(target=git["target"], target_head=target_head)
    # no git command runs after the CLI before the configuration is checked: what the CLI wrote there could run a program in it
    problem = config_problem(repo, git["url"])
    if problem:
        result["reason"] = f"refused to push: {problem}"
        step("push", False, started, error=result["reason"])
        return result
    if merging is not None and target_head and settle_merge(order, repo, merging, result, started):
        result["unresolved"] = (
            True  # (the branch is as the run found it: that is what the facts say)
        )
        result.update(target_facts(order, repo, target_head, started_from))
        return result
    commit_and_push(order, token, repo, started_from, continued, result, started)
    if target_head:
        # the branch as the remote has it when the run pushed (or does not push at all: the copy is what is under review); else as the run found it
        tip = "HEAD" if result["pushed"] or not git.get("push", True) else started_from
        result.update(target_facts(order, repo, target_head, tip))
        result["merged"] = how_merged(order, repo, target_head, merging, result)
    return result


def how_merged(
    order: dict[str, Any],
    repo: str,
    target_head: str,
    merging: dict[str, Any] | None,
    result: dict[str, Any],
) -> str:
    """What became of the merge, by what is in the working copy now (not by what was pushed): ``not_asked`` when the run did not bring the target in;
    else the outcome of the job's merge, ``conflicts_resolved`` when it conflicted and the target is in, and ``aborted`` when the target is not in
    the working branch any more (the CLI aborted the merge or took it out). A conflicted merge also says which files conflicted."""
    if merging is None:
        return "not_asked"
    outcome = str(merging["outcome"])
    if outcome == "conflicts":
        put_conflicts(result, merging["conflicts"])
    contained = run_git(
        ["merge-base", "--is-ancestor", target_head, "HEAD"], local_git_environment(order), repo
    ).returncode
    if contained == 1:
        return "aborted"
    return "conflicts_resolved" if outcome == "conflicts" else outcome


def commit_and_push(
    order: dict[str, Any],
    token: str,
    repo: str,
    started_from: str,
    continued: bool,
    result: dict[str, Any],
    started: float,
) -> None:
    """The part of :func:`push` after the configuration was found to be a clone's own: commit what is left, push (``result`` is filled in)."""
    git = order["git"]
    named = bool(git.get("named"))
    local = local_git_environment(order)
    status = run_git(["status", "--porcelain", "--untracked-files=all"], local, repo)
    files = [line[3:] for line in status.stdout.splitlines()]
    moved = named and run_git(["rev-parse", "HEAD"], local, repo).stdout.strip() != started_from
    if (
        not files and not moved
    ):  # (a CLI that committed its own work on a branch the user named has something to push)
        result["reason"] = "the agent changed nothing"
        step("push", True, started, skipped=True)
        return
    result["changed_files"] = files[:50]
    if files:
        run_git(["add", "-A"], local, repo)
        message = str(git.get("commit_message") or "Changes by an external coding agent")
        committed = run_git(["commit", "--quiet", "--no-verify", "-m", message], local, repo)
        if committed.returncode != 0:
            result["reason"] = "the commit failed: " + committed.stderr.strip()[-200:]
            step("push", False, started, error=result["reason"])
            return
    result["commit"] = run_git(["rev-parse", "HEAD"], local, repo).stdout.strip()
    result["diffstat"] = run_git(
        ["diff", "--stat", started_from, "HEAD"], local, repo
    ).stdout.strip()[-1200:]
    if not git.get("push", True):
        step("push", False, started)
        return
    if named:
        # only the commits on top of what the run started from may be pushed: with the expected value below a rewritten history would pass the
        # lease (the branch is where the clone found it), so it is refused here, before anything is sent
        descends = run_git(["merge-base", "--is-ancestor", started_from, "HEAD"], local, repo)
        if descends.returncode != 0:
            result["reason"], result["refused"] = rewritten_message(git["branch"]), True
            step("push", False, started, error=result["reason"])
            return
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
    target_head: str | None = (
        None  # the commit the target was at when it was fetched (a run with a target)
    )
    merging: dict[str, Any] | None = (
        None  # what the job's merge did before the CLI (a run that brings the target in)
    )
    bridge: RelayBridge | None = (
        None  # the way to the relay (a run that uses it): up before anything is cloned or started
    )
    try:
        bridge = start_relay(order)
        if order.get("git") is not None:
            # a branch the user named is looked up first, whether the run pushes or not: a run that only reads the branch has to work on it too; so is
            # a run with a target, which has to be there
            git = order["git"]
            wanted = bool(git.get("named") or git.get("target"))
            exists = look_at_remote(order, token) if wanted else False
            repo, started_from = clone(order, token, exists)
            if git.get("target"):
                target_head = fetch_target(order, token, repo)
                if git.get("bring_in"):
                    merging = merge_in(order, repo, started_from, target_head)
        cli_status, last = run_cli(order, key, repo)
        if order.get("git") is not None:
            if cli_status == 0:
                git_result = push(order, token, repo, started_from, exists, target_head, merging)
                refused = git_result.pop(
                    "refused", False
                )  # the branch is not as the run found it, or the history was rewritten
                unresolved = git_result.pop("unresolved", False)  # the merge is not resolved
                if refused:
                    code = EXIT_BRANCH
                elif unresolved:
                    code = EXIT_MERGE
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
                if (
                    target_head
                ):  # what was fetched before the CLI ran; no git command runs after one that failed
                    git_result.update(target=order["git"]["target"], target_head=target_head)
                if (
                    merging is not None
                ):  # nothing was concluded, nothing is pushed: a conflict is left, a clean merge is only in the copy
                    left = merging["outcome"] == "conflicts"
                    git_result["merged"] = "conflicts_left" if left else merging["outcome"]
                    if left:
                        put_conflicts(git_result, merging["conflicts"])
                elif target_head:
                    git_result["merged"] = "not_asked"
    except StopError as stop:
        say(STEP_MARK, {"step": stop.step, "ok": False, "error": stop.message})
        if stop.code in (EXIT_BRANCH, EXIT_MERGE):
            # the branch is refused, or the target could not be brought in: say which and why where the result of a run is read
            reason: dict[str, Any] = {
                "branch": order["git"]["branch"],
                "pushed": False,
                "reason": stop.message,
            }
            if stop.code == EXIT_MERGE:
                reason.update(
                    started_from=started_from,
                    target=order["git"]["target"],
                    target_head=target_head,
                )
            say(GIT_MARK, reason)
        return stop.code
    except subprocess.TimeoutExpired:
        say(STEP_MARK, {"step": "git", "ok": False, "error": "a git step took too long"})
        return EXIT_PUSH
    finally:
        if bridge is not None:
            finish_relay(bridge)
    # the very last lines, so that they are in the tail the runner always keeps: what was pushed, then the CLI's last line
    if git_result is not None:
        for key in (
            "changed_files",
            "conflicts",
        ):  # (what is cut is the end of a list: its length says how far it went)
            files = git_result.get(key) or []
            while (
                files
                and len(json.dumps(git_result, separators=(",", ":")).encode()) > GIT_LIMIT_BYTES
            ):
                files.pop()
                git_result[f"{key}_truncated"] = True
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
