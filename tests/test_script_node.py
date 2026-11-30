"""The Code node (ADR-118): the policy of its job, the runner's definition of the container, the host of the script, the checks of the
result the script hands back, the node in the engine and its settings. The boundaries of the container are in ``tests/sandbox``."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import script_runner
from openartifact.engine.code_runner import LocalRuntime
from openartifact.engine.context import RunContext, RunView
from openartifact.engine.executors import EXECUTORS, Limits
from openartifact.engine.results import ResultFile
from openartifact.engine.script_runner import (
    DETAIL_EXCERPT_CHARS,
    DETAIL_TOTAL_CHARS,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_TOTAL_BYTES,
    ScriptResultError,
    check_files,
    check_path,
    files_detail,
    interpret_script,
    parse_result,
)
from openartifact.models import NodeKind
from openartifact.runtime import job_entry, script_host
from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits, PolicyError, policy_for
from openartifact.runtime.protocol import (
    RESULT_MAX_BYTES,
    JobLimits,
    JobOutcome,
    JobRequest,
    StreamOutput,
)
from openartifact.runtime.runner import (
    SCRIPT_MAX_PROCESSES,
    Runner,
    RunnerSettings,
    _RefusedError,
    _take_result,
    container_definition,
)
from tests.helpers import graph_url, post

LIMITS = JobLimits(
    timeout_seconds=30,
    memory_mb=256,
    processes=32,
    cpus=1.0,
    file_mb=8,
    open_files=64,
    output_bytes=4096,
)


def _settings(**changes: Any) -> RunnerSettings:
    return RunnerSettings(image="openartifact:test", _env_file=None, **changes)  # type: ignore[call-arg]


def _request(**changes: Any) -> JobRequest:
    base: dict[str, Any] = {
        "job_id": "a" * 32,
        "language": "python",
        "code": "result = {}",
        "limits": LIMITS,
        "kind": "script",
    }
    return JobRequest(**{**base, **changes})


# ── the policy of the job ────────────────────────────────────────────


def test_a_code_node_is_python_with_no_network_workspace_or_secret_whatever_its_settings_say() -> (
    None
):
    operator = OperatorLimits(network_allowed=True, external_network_allowed=True)
    policy = policy_for(
        "script",
        {"language": "sh", "network": True, "workspace": "repo", "workspace_access": "write"},
        operator,
    )
    assert (policy.language, policy.network, policy.workspace) == ("python", False, None)
    assert (policy.job_kind, policy.secret_names) == ("script", ())


def test_a_code_node_takes_no_secret() -> None:
    with pytest.raises(PolicyError, match=r"^A Code node takes no secrets$") as refused:
        policy_for("script", {}, OperatorLimits(), ("API_KEY",))
    assert refused.value.kind == "invalid_input"


@pytest.mark.parametrize("timeout", [0, 601, -5])
def test_the_timeout_of_a_code_node_is_one_to_six_hundred_seconds(timeout: int) -> None:
    with pytest.raises(PolicyError, match=r"The timeout must be 1 to 600 seconds"):
        policy_for("script", {"timeout_seconds": timeout}, OperatorLimits())


def test_a_code_node_gets_few_processes_whatever_the_operator_allows_and_may_lower_its_output() -> (
    None
):
    operator = OperatorLimits(processes=500, output_bytes=65536)
    policy = policy_for("script", {"output_limit_bytes": 2048}, operator)
    assert policy.limits.processes == 16 == SCRIPT_MAX_PROCESSES
    assert policy.limits.output_bytes == 2048
    raised = policy_for("script", {"output_limit_bytes": 10_000_000}, operator)
    assert raised.limits.output_bytes == 65536  # never above the instance's limit
    # Execute Command keeps what it had: the operator's number of processes
    assert policy_for("code", {}, operator).limits.processes == 500


# ── what the runner makes of a script job ────────────────────────────


def test_a_script_job_container_has_the_hardening_of_every_job_and_a_job_directory_that_cannot_run_code() -> (
    None
):
    script = container_definition(
        _settings(network="jobs-net"),
        "a" * 32,
        LIMITS,
        234_567,
        None,
        None,
        1_900_000_000,
        "script",
    )
    plain = container_definition(
        _settings(network="jobs-net"), "a" * 32, LIMITS, 234_567, None, None, 1_900_000_000, "code"
    )
    host = script["HostConfig"]
    assert host["NetworkMode"] == "none" and script["NetworkDisabled"] is True
    assert host["Binds"] == [] and "Mounts" not in host
    assert host["ReadonlyRootfs"] is True and host["CapDrop"] == ["ALL"]
    assert host["SecurityOpt"] == ["no-new-privileges:true"] and host["Privileged"] is False
    assert host["LogConfig"]["Type"] == "none" and host["Init"] is True
    assert (
        script["Image"] == "openartifact:test"
    )  # the application's own image, never the agent image
    assert "noexec" in host["Tmpfs"]["/job"]
    assert (
        "noexec" not in plain["HostConfig"]["Tmpfs"]["/job"]
    )  # Execute Command keeps its definition
    # apart from the mount option of /job nothing differs from a code job's container
    host_plain = plain["HostConfig"]
    assert {k: v for k, v in host.items() if k != "Tmpfs"} == {
        k: v for k, v in host_plain.items() if k != "Tmpfs"
    }
    assert host["Tmpfs"]["/tmp"] == host_plain["Tmpfs"]["/tmp"]


def test_a_script_job_has_no_network_even_if_a_network_is_passed_to_the_definition() -> None:
    found = container_definition(
        _settings(network="jobs-net"), "b" * 32, LIMITS, 234_567, "jobs-net", None, 1, "script"
    )
    assert found["HostConfig"]["NetworkMode"] == "none" and found["NetworkDisabled"] is True


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"network": True}, "A script job gets no network access"),
        ({"env": {"API_KEY": "v"}}, "A script job gets no secrets or environment variables"),
    ],
)
def test_the_runner_refuses_a_script_job_that_asks_for_more_than_the_code(
    changes: dict[str, Any], message: str
) -> None:
    runner = Runner(_settings(network="jobs-net", workspaces="repo=/srv/repo:ro"))
    with pytest.raises(_RefusedError, match=f"^{message}") as refused:
        runner.check(_request(**changes))
    assert refused.value.kind == "permission_denied"


def test_a_script_job_with_a_workspace_is_no_request_at_all() -> None:
    with pytest.raises(ValueError, match="a host workspace is for code jobs only"):
        _request(workspace={"name": "repo", "access": "read"})


def test_a_script_job_in_another_language_is_no_request_at_all() -> None:
    with pytest.raises(ValueError, match="a script job is Python only"):
        _request(language="sh")


def test_the_runner_lowers_the_processes_of_a_script_job_to_a_few() -> None:
    runner = Runner(_settings(processes_max=512))
    limits, network, workspace = runner.check(
        _request(limits={**LIMITS.model_dump(), "processes": 400})
    )
    assert limits.processes == SCRIPT_MAX_PROCESSES
    assert (network, workspace) == (None, None)
    # a code job keeps what it asked for, up to the ceiling
    plain, _, _ = runner.check(
        _request(kind="code", language="sh", limits={**LIMITS.model_dump(), "processes": 400})
    )
    assert plain.processes == 400


def test_a_request_cannot_choose_the_image_of_a_script_job() -> None:
    raw = {"job_id": "d" * 32, "language": "python", "code": "x", "kind": "script"}
    for extra in ({"image": "alpine"}, {"binds": ["/:/host"]}, {"NetworkMode": "host"}):
        with pytest.raises(ValueError):
            JobRequest.model_validate({**raw, "limits": LIMITS.model_dump(), **extra})


def test_the_result_the_entry_wrote_is_taken_off_the_channel_and_the_last_one_counts() -> None:
    channel = StreamOutput(
        head='\nOPENARTIFACT_RESULT:{"ok": true, "result": 1}\nsome words\nOPENARTIFACT_RESULT:{"ok": true, "result": null}\n'
    )
    rest, found = _take_result(channel)
    assert found == '{"ok": true, "result": null}'
    assert "OPENARTIFACT_RESULT" not in rest.head and "some words" in rest.head


def test_a_cut_channel_gives_no_half_a_result() -> None:
    rest, found = _take_result(StreamOutput(head='OPENARTIFACT_RESULT:{"ok": tr', cut=True))
    assert found is None and rest.head == ""


def test_a_channel_without_a_result_stays_as_it_is() -> None:
    channel = StreamOutput(head="The script host failed\n")
    assert _take_result(channel) == (channel, None)


def test_the_result_of_a_job_is_bounded_by_its_channel() -> None:
    with pytest.raises(ValueError, match="at most"):
        JobOutcome(result="x" * (RESULT_MAX_BYTES + 1))


async def test_the_local_runtime_never_runs_a_code_node() -> None:
    policy = policy_for("script", {}, OperatorLimits())
    outcome = await LocalRuntime().run(Job(policy, "result = {}", None, {}, "n"))
    assert outcome.error_kind == "unavailable"
    assert (
        outcome.error
        == "The Code node runs only in the sandbox (OPENARTIFACT_CODE_RUNTIME=sandbox)"
    )
    assert outcome.exit_code is None  # nothing ran


# ── the entry hands the result on ────────────────────────────────────


def _entry_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, content: bytes | None
) -> bytes | None:
    path = tmp_path / "result.json"
    monkeypatch.setattr(job_entry, "RESULT_FILE", str(path))
    if content is not None:
        path.write_bytes(content)
    return job_entry._result_line()


def test_the_entry_hands_on_one_line_of_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    got = _entry_result(monkeypatch, tmp_path, b'{"ok": true,\n"result": {"output": "a"}}\r\n')
    assert got is not None and json.loads(got) == {"ok": True, "result": {"output": "a"}}
    assert b"\n" not in got and b"\r" not in got


def test_the_entry_hands_on_nothing_when_the_host_wrote_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert _entry_result(monkeypatch, tmp_path, None) is None


def test_the_entry_does_not_follow_a_link_the_script_put_in_place_of_the_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("not for the application")
    (tmp_path / "result.json").symlink_to(secret)
    monkeypatch.setattr(job_entry, "RESULT_FILE", str(tmp_path / "result.json"))
    assert job_entry._result_line() is None


def test_the_entry_reports_a_result_beyond_its_bound_as_an_error_never_as_half_of_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(job_entry, "RESULT_MAX_BYTES", 100)
    got = _entry_result(monkeypatch, tmp_path, b"x" * 101)
    assert got is not None
    error = json.loads(got)
    assert error["ok"] is False and error["error"]["type"] == "ResultTooLarge"


# ── the host of the script (run here as the container runs it, without the container) ──────────


def _host(
    tmp_path: Path, code: str, context: str | None = '{"card": {"title": "T"}}'
) -> tuple[int, dict[str, Any], str]:
    """The exit code, the envelope the host wrote and what it printed, for ``code`` run by the host in an empty working directory."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    (tmp_path / "script.py").write_text(code, encoding="utf-8")
    if context is not None:
        (tmp_path / "context.json").write_text(context, encoding="utf-8")
    result = tmp_path / "result.json"
    result.unlink(missing_ok=True)
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            script_host.__file__,
            str(tmp_path / "script.py"),
            str(tmp_path / "context.json"),
            str(result),
        ],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    envelope = json.loads(result.read_text(encoding="utf-8")) if result.exists() else {}
    return done.returncode, envelope, done.stdout + done.stderr


def test_a_script_reads_the_context_and_hands_back_its_result(tmp_path: Path) -> None:
    code = (
        "import json, re, csv, datetime, math\n"
        "title = context['card']['title']\n"
        "result = {'output': title.lower(), 'data': {'n': math.floor(2.5)}, 'files': [{'path': 'a.md', 'content': 'x'}]}\n"
    )
    exit_code, envelope, _ = _host(tmp_path, code)
    assert exit_code == 0
    assert envelope == {
        "ok": True,
        "result": {"output": "t", "data": {"n": 2}, "files": [{"path": "a.md", "content": "x"}]},
    }


def test_a_script_without_a_result_ends_well_and_its_prints_are_its_output(tmp_path: Path) -> None:
    exit_code, envelope, shown = _host(tmp_path, "print('hello')")
    assert exit_code == 0
    assert envelope == {
        "ok": True,
        "result": None,
        "work_files": {"files": [], "problems": []},
    }, "no result and nothing written: the working directory is searched and found empty"
    assert "hello" in shown


def test_a_script_may_work_in_its_working_directory(tmp_path: Path) -> None:
    code = "open('note.txt', 'w').write('x')\nresult = {'output': open('note.txt').read()}\n"
    exit_code, envelope, _ = _host(tmp_path, code)
    assert exit_code == 0 and envelope["result"] == {"output": "x"}
    assert (tmp_path / "work" / "note.txt").read_text() == "x"


@pytest.mark.parametrize(
    "module",
    [
        "os",
        "sys",
        "subprocess",
        "socket",
        "ctypes",
        "importlib",
        "pathlib",
        "shutil",
        "tempfile",
        "builtins",
        "gc",
        "urllib.request",
        "http.client",
        "pickle",
        "threading",
        "asyncio",
    ],
)
def test_a_module_that_is_not_on_the_list_is_refused_by_import(tmp_path: Path, module: str) -> None:
    exit_code, envelope, _ = _host(tmp_path, f"import {module}\nresult = {{}}")
    assert exit_code == 1
    assert envelope["ok"] is False and envelope["error"]["type"] == "ImportError"
    assert "is not available in a Code node" in envelope["error"]["message"]
    assert envelope["error"]["line"] == 1


def test_the_dunder_import_of_the_script_is_guarded_too(tmp_path: Path) -> None:
    exit_code, envelope, _ = _host(tmp_path, "m = __import__('os')")
    assert exit_code == 1 and envelope["error"]["message"].startswith(
        "The module 'os' is not available"
    )


@pytest.mark.parametrize(
    "line",
    [
        "from os import path",
        "from urllib import request",
        "from json import decoder",
        "from xml import etree",
        "from . import x",
        "import xml",
    ],
)
def test_a_name_that_leads_to_a_module_off_the_list_is_refused_too(
    tmp_path: Path, line: str
) -> None:
    exit_code, envelope, _ = _host(tmp_path, f"{line}\n")
    assert exit_code == 1 and envelope["error"]["type"] == "ImportError"


@pytest.mark.parametrize(
    "line",
    [
        "from urllib import parse",
        "from collections import OrderedDict, abc",
        "import xml.etree.ElementTree as ET",
        "from datetime import datetime, timezone",
        "from collections import *",
        "import html.parser",
    ],
)
def test_the_names_the_list_allows_are_importable_in_each_form(tmp_path: Path, line: str) -> None:
    exit_code, envelope, shown = _host(tmp_path, f"{line}\n")
    assert exit_code == 0, shown
    assert envelope["ok"] is True


def test_open_outside_the_working_directory_is_refused_for_reading_and_writing(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    for code in (
        f"open({str(outside)!r}).read()",
        f"open({str(outside)!r}, 'w')",
        "open('../secret.txt').read()",
        "open('/etc/passwd').read()",
        "open(3)",
    ):
        exit_code, envelope, _ = _host(tmp_path, code)
        assert exit_code == 1, code
        assert envelope["error"]["type"] == "PermissionError", code
        assert (
            "working directory" in envelope["error"]["message"]
            or "by path" in envelope["error"]["message"]
        ), code
    assert outside.read_text() == "secret"


def test_a_link_in_the_working_directory_does_not_lead_out_of_it(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "link").symlink_to(outside)
    exit_code, envelope, _ = _host(tmp_path, "open('link').read()")
    assert exit_code == 1 and envelope["error"]["type"] == "PermissionError"


# The audit hook: the second layer. These scripts take the real builtins by the back door, which the guarded import and open do not stop;
# the hook refuses the action itself. (This shows the layer; it is depth, not a boundary: ADR-118, section 5.)
BACK_DOOR = "real = __import__.__globals__['__builtins__']\nos = real.__import__('os')\n"


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("os.system('echo hi')", "os.system is not available"),
        ("os.fork()", "os.fork is not available"),
        ("os.kill(1, 0)", "os.kill is not available"),
        ("os.execv('/bin/true', ['true'])", "os.exec is not available"),
        ("os.chdir('/')", "os.chdir is not available"),
        ("os.symlink('/etc/passwd', 'x')", "os.symlink is not available"),
        ("os.listdir('/etc')", "may only list its working directory"),
        ("os.mkdir('/job-x')", "may only change files in its working directory"),
        ("os.remove('/etc/hostname')", "may only change files in its working directory"),
        ("os.open('/etc/passwd', 0)", "may only use files in its working directory"),
        ("real.open('/etc/passwd')", "may only use files in its working directory"),
        ("import io; io.open('/etc/passwd')", "may only use files in its working directory"),
        ("real.__import__('subprocess').run(['id'])", "is not available in a Code node"),
        ("real.__import__('socket').socket()", "is not available in a Code node"),
        ("real.__import__('importlib').import_module('ctypes')", "is not available in a Code node"),
        (
            "real.__import__('importlib').import_module('sqlite3')",
            "is not available in a Code node",
        ),
        (
            "real.__import__('importlib').import_module('multiprocessing')",
            "is not available in a Code node",
        ),
    ],
)
def test_the_audit_hook_refuses_the_action_though_the_script_got_hold_of_the_functions(
    tmp_path: Path, code: str, message: str
) -> None:
    exit_code, envelope, _ = _host(tmp_path, BACK_DOOR + code)
    assert exit_code == 1, envelope
    assert envelope["error"]["type"] in {"PermissionError", "ImportError"}
    assert message in envelope["error"]["message"]


def test_native_code_the_script_wrote_cannot_be_loaded(tmp_path: Path) -> None:
    code = (
        BACK_DOOR
        + "machinery = real.__import__('importlib.machinery', fromlist=['ExtensionFileLoader', 'ModuleSpec'])\n"
        + "open('p.so', 'wb').write(b'\\x7fELF')\n"
        + "loader = machinery.ExtensionFileLoader('p', 'p.so')\n"
        + "loader.create_module(machinery.ModuleSpec('p', loader, origin='p.so'))\n"
    )
    exit_code, envelope, _ = _host(tmp_path, code)
    assert exit_code == 1, envelope
    assert envelope["error"]["type"] == "PermissionError"
    assert (
        envelope["error"]["message"]
        == "The module p cannot be loaded from outside the Python library"
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/usr/lib/python3.12/json/__init__.py", True),
        ("/usr/lib/python3.12", True),
        ("/usr/lib/python3.12/lib-dynload/_json.so", True),
        (
            "/usr/lib/python3.12/site-packages/fastapi/__init__.py",
            False,
        ),  # the application's dependencies are none of the script's business
        ("/usr/lib/python3.12/dist-packages/x.py", False),
        ("/usr/lib/python3.12x/evil.py", False),  # a name that only starts like the root
        ("/usr/lib/python3/other.py", False),
        ("/etc/passwd", False),
        ("/job/work/plugin.py", False),
    ],
)
def test_only_the_standard_library_is_read_not_what_is_installed_beside_it(
    path: str, expected: bool
) -> None:
    assert script_host._library(path, ("/usr/lib/python3.12",)) is expected


def test_an_exception_of_the_script_is_reported_with_its_line_and_nothing_of_the_host(
    tmp_path: Path,
) -> None:
    code = "def f(x):\n    return 1 / x\n\nvalue = 0\nresult = f(value)\n"
    exit_code, envelope, shown = _host(tmp_path, code)
    assert exit_code == 1
    assert envelope == {
        "ok": False,
        "error": {"type": "ZeroDivisionError", "message": "division by zero", "line": 2},
    }
    assert (
        "line 2, in f: return 1 / x" in shown and "line 5, in <module>: result = f(value)" in shown
    )
    assert "script_host" not in shown and "Traceback (most recent call last)" not in shown
    assert "site-packages" not in shown and "/usr" not in shown


def test_an_exception_from_the_library_shows_the_line_of_the_script_that_called_it(
    tmp_path: Path,
) -> None:
    exit_code, envelope, shown = _host(tmp_path, "import json\njson.loads('{')\n")
    assert exit_code == 1
    assert envelope["error"]["type"] == "JSONDecodeError" and envelope["error"]["line"] == 2
    assert "decoder.py" not in shown and "script_host" not in shown


def test_a_syntax_error_is_reported_with_its_line(tmp_path: Path) -> None:
    exit_code, envelope, _ = _host(tmp_path, "x = 1\ny = (\n")
    assert exit_code == 1
    assert envelope["error"]["type"] == "SyntaxError" and envelope["error"]["line"] == 2


def test_a_long_message_is_cut(tmp_path: Path) -> None:
    _, envelope, _ = _host(tmp_path, "raise ValueError('x' * 5000)")
    assert len(envelope["error"]["message"]) == 500


def test_a_result_that_is_not_json_is_an_error_not_a_crash(tmp_path: Path) -> None:
    exit_code, envelope, _ = _host(tmp_path, "result = {'data': {1, 2}}")
    assert exit_code == 0
    assert envelope["ok"] is False and envelope["error"]["type"] == "ResultError"
    assert envelope["error"]["message"] == "The result is not plain JSON text (TypeError)"


def test_not_a_number_is_no_json_either(tmp_path: Path) -> None:
    _, envelope, _ = _host(tmp_path, "result = {'data': {'x': float('nan')}}")
    assert envelope["ok"] is False and envelope["error"]["type"] == "ResultError"


def test_exit_with_a_code_is_a_failure_and_exit_without_one_is_not(tmp_path: Path) -> None:
    exit_code, envelope, _ = _host(tmp_path, "raise SystemExit(3)")
    assert exit_code == 1 and envelope["error"]["type"] == "SystemExit"
    assert envelope["error"]["message"] == "The script ended with exit code 3"
    exit_code, envelope, _ = _host(tmp_path, "result = {'output': 'a'}\nraise SystemExit")
    assert exit_code == 0 and envelope["result"] == {"output": "a"}


def test_a_script_has_neither_input_nor_the_interactive_builtins(tmp_path: Path) -> None:
    for name in ("input", "breakpoint", "help", "exit", "quit"):
        exit_code, envelope, _ = _host(tmp_path, f"{name}")
        assert exit_code == 1 and envelope["error"]["type"] == "NameError", name


def test_the_host_without_a_context_gives_the_script_an_empty_one(tmp_path: Path) -> None:
    exit_code, envelope, _ = _host(
        tmp_path, "result = {'data': {'keys': len(context)}}", context=None
    )
    assert exit_code == 0 and envelope["result"] == {"data": {"keys": 0}}


# ── the checks of the result (in the application, never in the container) ───────────────────────


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("../x.md", r"has an empty, '\.' or '\.\.' part"),
        ("a/../x.md", r"has an empty, '\.' or '\.\.' part"),
        ("a//x.md", r"has an empty, '\.' or '\.\.' part"),
        ("./x.md", r"has an empty, '\.' or '\.\.' part"),
        ("/etc/passwd", r"is absolute"),
        ("\\windows\\x", r"is absolute"),
        ("C:/x", r"is absolute"),
        ("a\\b.md", r"holds a backslash"),
        ("a/b/c/d/e/f/g/h/i.md", r"nested deeper than 8 folders"),
        ("x" * 201, r"is longer than 200 characters"),
        (("y" * 101) + ".md", r"is longer than 100 characters"),
        ("a\x00b", r"character that is not allowed"),
        ("a\nb", r"character that is not allowed"),
        ("a\u202eb.md", r"character that is not allowed"),
        ("a*b", r"character that is not allowed"),
        ("ab:c", r"character that is not allowed"),
        ("report ", r"starts with a space or ends with a space or a dot"),
        ("report.", r"starts with a space or ends with a space or a dot"),
        ("Ste\u0301phane.md", r"not in normalised form"),
        ("", r"needs a path that is text"),
        (5, r"needs a path that is text"),
        (None, r"needs a path that is text"),
    ],
)
def test_a_path_that_leaves_the_work_folder_or_is_not_plain_is_refused_for_its_reason(
    path: Any, message: str
) -> None:
    with pytest.raises(ScriptResultError, match=message):
        check_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "a.md",
        "report/summary.md",
        "Prüfbericht.md",
        "notes/2026-11-30 audit_v2.txt",
        ".gitignore",
        "x/y/z.tar.gz",
        "日本語.txt",
    ],
)
def test_a_plain_relative_path_passes(path: str) -> None:
    assert check_path(path) == path


def test_files_are_a_list_of_path_and_text() -> None:
    files = check_files(
        [{"path": "a.md", "content": "Hello\n"}, {"path": "dir/b.csv", "content": "1,2\n"}]
    )
    assert files == [ResultFile("a.md", "Hello\n"), ResultFile("dir/b.csv", "1,2\n")]
    assert check_files(None) == [] and check_files([]) == []


def test_too_many_files_are_refused() -> None:
    many = [{"path": f"f{n}.txt", "content": ""} for n in range(MAX_FILES + 1)]
    with pytest.raises(
        ScriptResultError, match=rf"at most {MAX_FILES} files \(this one has {MAX_FILES + 1}\)"
    ):
        check_files(many)
    assert len(check_files(many[:MAX_FILES])) == MAX_FILES


def test_a_file_beyond_its_size_is_refused_and_one_at_the_size_passes() -> None:
    with pytest.raises(
        ScriptResultError,
        match=rf"The file 'big.txt' is {MAX_FILE_BYTES + 1} bytes, more than the 1024 KiB",
    ):
        check_files([{"path": "big.txt", "content": "x" * (MAX_FILE_BYTES + 1)}])
    assert check_files([{"path": "ok.txt", "content": "x" * MAX_FILE_BYTES}])


def test_the_size_counts_bytes_not_characters() -> None:
    umlauts = "ä" * (MAX_FILE_BYTES // 2 + 1)  # two bytes each
    with pytest.raises(ScriptResultError, match=r"is \d+ bytes, more than"):
        check_files([{"path": "u.txt", "content": umlauts}])


def test_the_files_together_are_bounded() -> None:
    each = "x" * MAX_FILE_BYTES
    six = [{"path": f"f{n}.txt", "content": each} for n in range(6)]
    with pytest.raises(ScriptResultError, match=r"together are more than the 5 MiB"):
        check_files(six)
    assert MAX_TOTAL_BYTES == 5 * MAX_FILE_BYTES
    assert len(check_files(six[:5])) == 5


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"\x89PNG", r"is not text: version 1 takes text files only"),
        (12, r"is not text: version 1 takes text files only"),
        (None, r"is not text: version 1 takes text files only"),
        (["a"], r"is not text: version 1 takes text files only"),
        ("a\x00b", r"holds a NUL character: it is not text"),
        ("lone \ud800 surrogate", r"is not valid Unicode text"),
    ],
)
def test_a_file_that_is_not_text_is_refused(content: Any, message: str) -> None:
    if isinstance(
        content, bytes
    ):  # JSON has no bytes: a script that sends them sends a list of numbers or text
        content = list(content)
    with pytest.raises(ScriptResultError, match=message):
        check_files([{"path": "x.bin", "content": content}])


@pytest.mark.parametrize(
    "item",
    [
        {"path": "a.md"},
        {"content": "x"},
        {"path": "a.md", "content": "x", "mode": "0755"},
        "a.md",
        ["a.md", "x"],
    ],
)
def test_a_file_is_exactly_a_path_and_a_content(item: Any) -> None:
    with pytest.raises(
        ScriptResultError, match=r"^Each file is an object with exactly 'path' and 'content'$"
    ):
        check_files([item])


def test_files_must_be_a_list() -> None:
    with pytest.raises(ScriptResultError, match=r"^'files' must be a list of \{path, content\}$"):
        check_files({"a.md": "x"})


def test_one_path_twice_and_a_file_that_is_also_a_folder_are_refused() -> None:
    with pytest.raises(
        ScriptResultError, match=r"'A.md' is used twice \(case does not tell paths apart\)"
    ):
        check_files([{"path": "a.md", "content": ""}, {"path": "A.md", "content": ""}])
    with pytest.raises(ScriptResultError, match=r"'a/b' is both a file and a folder"):
        check_files([{"path": "a", "content": ""}, {"path": "a/b", "content": ""}])
    with pytest.raises(ScriptResultError, match=r"'a' is both a file and a folder"):
        check_files([{"path": "a/b", "content": ""}, {"path": "a", "content": ""}])


def test_the_result_has_output_data_and_files_and_nothing_else() -> None:
    parsed = parse_result(
        {"output": "o", "data": {"k": [1, 2]}, "files": [{"path": "a", "content": "b"}]}
    )
    assert (parsed.output, parsed.data, parsed.files) == (
        "o",
        {"k": [1, 2]},
        [ResultFile("a", "b")],
    )
    assert parse_result(None) == script_runner.ScriptResult(None, {}, [])
    assert parse_result({}) == script_runner.ScriptResult(None, {}, [])


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([1, 2], r"^'result' must be an object with output, data and files$"),
        ("text", r"^'result' must be an object"),
        (
            {"vars": {}},
            r"^'result' has the unknown key 'vars': only output, data and files are known$",
        ),
        ({"output": 5}, r"^'output' must be text$"),
        ({"data": [1]}, r"^'data' must be an object$"),
        ({"data": {"files": []}}, r"^'data' may not have the key 'files'"),
        ({"data": {"text": "x" * 20000}}, r"'data' is longer than 16384 characters as JSON"),
    ],
)
def test_a_result_that_breaks_the_contract_says_which_part(raw: Any, message: str) -> None:
    with pytest.raises(ScriptResultError, match=message):
        parse_result(raw)


# ── how a job's outcome becomes the node's result ────────────────────


def _outcome(
    result: Any = None, *, envelope: dict[str, Any] | None = None, **changes: Any
) -> JobOutcome:
    text = json.dumps(envelope if envelope is not None else {"ok": True, "result": result})
    base: dict[str, Any] = {
        "exit_code": 0,
        "stdout": StreamOutput(head="printed\n"),
        "duration": 0.5,
        "result": text,
    }
    return JobOutcome(**{**base, **changes})


def test_a_passing_script_gives_output_data_and_the_files_by_their_listing() -> None:
    outcome = _outcome(
        {"output": "done", "data": {"n": 2}, "files": [{"path": "r/a.md", "content": "Hi ä"}]}
    )
    result = interpret_script(outcome, 30, 256)
    assert (result.outcome, result.success, result.output, result.reason) == (
        "pass",
        True,
        "done",
        None,
    )
    assert result.exit_code == 0 and result.error_kind == ""
    assert result.files == [ResultFile("r/a.md", "Hi ä")]
    assert result.data is not None
    assert result.data["n"] == 2
    [listed] = result.data["files"]
    assert set(listed) == {"path", "size", "sha256"}
    assert (listed["path"], listed["size"]) == ("r/a.md", 5)  # bytes: the umlaut has two
    assert len(listed["sha256"]) == 64
    assert "Hi" not in json.dumps(result.data), "the context holds the listing, never the content"


def test_without_output_what_the_script_printed_is_the_output() -> None:
    result = interpret_script(_outcome({"data": {"a": 1}}), 30, 256)
    assert (
        result.output == "printed\n" and result.data == {"a": 1, "files": []} and result.files == []
    )


def test_with_an_output_the_prints_are_dropped_and_a_failure_keeps_them() -> None:
    """The claims of the help of the Code field (ADR-118 add.): print is the output only without result["output"]; a failed step keeps it."""
    passed = interpret_script(_outcome({"output": "chosen"}), 30, 256)
    assert passed.output == "chosen" and "printed" not in passed.output
    envelope = {"ok": False, "error": {"type": "KeyError", "message": "'x'", "line": 3}}
    failed_step = interpret_script(_outcome(envelope=envelope, exit_code=1), 30, 256)
    assert failed_step.outcome == "fail" and "printed" in failed_step.output


def test_a_script_that_sets_no_result_passes_with_its_prints() -> None:
    result = interpret_script(_outcome(None), 30, 256)
    assert (result.outcome, result.output, result.data) == ("pass", "printed\n", {"files": []})


def test_a_result_that_breaks_the_contract_fails_the_node_with_the_reason() -> None:
    result = interpret_script(_outcome({"files": [{"path": "../x", "content": ""}]}), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason is not None
    assert result.reason.startswith(
        "The result of the script does not fit: The path '../x' has an empty"
    )
    assert result.files == []  # nothing of a refused result is kept


def test_an_exception_of_the_script_is_the_reason_with_its_line_and_no_stack() -> None:
    envelope = {"ok": False, "error": {"type": "KeyError", "message": "'missing'", "line": 7}}
    result = interpret_script(_outcome(envelope=envelope, exit_code=1), 30, 256)
    assert (
        result.outcome == "fail" and result.error_kind == "script_failed" and result.exit_code == 1
    )
    assert result.reason == "The script raised KeyError: 'missing' (line 7)"
    assert "Traceback" not in (result.reason or "")


def test_the_reason_of_an_exception_is_bounded_even_if_the_envelope_is_forged() -> None:
    envelope = {
        "ok": False,
        "error": {"type": "T" * 500, "message": "m" * 5000, "line": "7; rm -rf /"},
    }
    result = interpret_script(_outcome(envelope=envelope, exit_code=1), 30, 256)
    assert result.reason is not None and len(result.reason) < 700 and "rm -rf" not in result.reason


def test_a_script_that_ended_without_a_result_line_fails_and_says_so() -> None:
    result = interpret_script(JobOutcome(exit_code=0, stdout=StreamOutput(head="x")), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_missing"
    assert result.reason is not None and result.reason.startswith(
        "The script ended without handing back a result"
    )


def test_a_forged_envelope_is_a_failure_not_a_crash() -> None:
    for text in ("not json", "[1]", '{"ok": "yes"}', '{"result": {}}'):
        result = interpret_script(JobOutcome(exit_code=0, result=text), 30, 256)
        assert result.outcome == "fail" and result.error_kind == "result_missing"


def test_a_timeout_the_memory_limit_and_a_signal_are_told_apart() -> None:
    timed = interpret_script(JobOutcome(timed_out=True, exit_code=137, duration=3.0), 3, 256)
    assert (timed.outcome, timed.error_kind, timed.reason) == (
        "fail",
        "timeout",
        "Timeout after 3 s",
    )
    memory = interpret_script(JobOutcome(exit_code=137, out_of_memory=True), 30, 256)
    assert (memory.error_kind, memory.reason) == (
        "script_failed",
        "Memory limit of 256 MiB exceeded",
    )
    killed = interpret_script(JobOutcome(exit_code=137, signal=9), 30, 256)
    assert killed.reason == "Killed by signal 9" and killed.exit_code == -9


def test_a_failure_of_the_host_is_not_blamed_on_the_script() -> None:
    result = interpret_script(
        JobOutcome(exit_code=70, stderr=StreamOutput(head="The script host failed\n")), 30, 256
    )
    assert result.reason == "The script could not be run (the host of the script failed)"
    assert "The script host failed" in result.output


def test_a_refusal_of_the_runner_is_the_nodes_failure_with_its_kind() -> None:
    result = interpret_script(
        JobOutcome(error="A script job gets no network access", error_kind="permission_denied"),
        30,
        256,
    )
    assert (result.outcome, result.error_kind) == ("fail", "permission_denied")


# ── the node in the engine ───────────────────────────────────────────


class _Runtime:
    """Stands in for the sandbox runtime: remembers the jobs it was given and answers with one outcome."""

    name = "sandbox"

    def __init__(self, outcome: JobOutcome) -> None:
        self.outcome = outcome
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        return self.outcome


def _node(**config: Any) -> dict[str, Any]:
    return {
        "id": "node-1",
        "name": "Code",
        "kind": "script",
        "config": {"code": "result = {}", **config},
    }


async def test_a_code_node_runs_through_the_sandbox_with_the_run_as_its_context() -> None:
    runtime = _Runtime(_outcome({"output": "ok", "files": [{"path": "a.txt", "content": "x"}]}))
    audit: list[tuple[Any, ...]] = []

    async def record(*args: Any) -> None:
        audit.append(args)

    limits = Limits(runtime=runtime, audit=record)
    view = RunView(RunContext({"vars": {"ticket": "T-1"}, "card": {"title": "Audit"}}))
    result = await EXECUTORS[NodeKind.SCRIPT].run(_node(timeout_seconds=7), limits, view)
    assert (
        result.outcome == "pass"
        and result.output == "ok"
        and result.files == [ResultFile("a.txt", "x")]
    )
    [job] = runtime.jobs
    assert (job.policy.kind, job.policy.job_kind, job.policy.language) == (
        "script",
        "script",
        "python",
    )
    assert (job.policy.network, job.policy.workspace, job.policy.limits.timeout_seconds) == (
        False,
        None,
        7,
    )
    assert dict(job.env) == {} and job.code == "result = {}"
    context = json.loads(job.context_json or "")
    assert context["vars"] == {"ticket": "T-1"} and context["card"]["title"] == "Audit"
    [(action, outcome, node_id, details)] = audit
    assert (action, outcome, node_id) == ("code.run", "ok", "node-1")
    assert details["kind"] == "script" and details["network"] is False and details["files"] == 1
    assert "code" not in details and "result = {}" not in json.dumps(
        details
    )  # never the code or the output


async def test_a_code_node_without_code_fails_before_anything_runs() -> None:
    runtime = _Runtime(_outcome({}))
    node = {"id": "n", "name": "Code", "kind": "script", "config": {"code": "  \n"}}
    result = await EXECUTORS[NodeKind.SCRIPT].run(node, Limits(runtime=runtime))
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "invalid_input",
        "The code is empty",
    )
    assert runtime.jobs == []


async def test_the_switch_of_the_code_node_forbids_it_without_touching_execute_command() -> None:
    runtime = _Runtime(_outcome({}))
    off = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(), Limits(runtime=runtime, code_scripts_enabled=False)
    )
    assert (off.outcome, off.error_kind) == ("fail", "permission_denied")
    assert off.reason is not None and "OPENARTIFACT_CODE_SCRIPTS_ENABLED" in off.reason
    assert runtime.jobs == []
    # Execute Command has its own switch: off here, on there
    command = {
        "id": "c",
        "name": "Cmd",
        "kind": "code",
        "config": {"code": "echo hi", "language": "sh"},
    }
    blocked = await EXECUTORS[NodeKind.CODE].run(
        command, Limits(code_nodes_enabled=False, runtime=runtime)
    )
    assert blocked.error_kind == "permission_denied" and "OPENARTIFACT_CODE_NODES_ENABLED" in (
        blocked.reason or ""
    )
    still = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(), Limits(code_nodes_enabled=False, runtime=runtime)
    )
    assert still.outcome == "pass", (
        "switching Execute Command off does not switch the Code node off"
    )


async def test_without_the_runner_the_code_node_fails_it_never_runs_anywhere_else() -> None:
    result = await EXECUTORS[NodeKind.SCRIPT].run(_node(), Limits(runtime=LocalRuntime()))
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason is not None and result.reason.startswith(
        "The Code node runs only in the sandbox"
    )


async def test_an_unreachable_runner_is_a_clear_failure(tmp_path: Path) -> None:
    from openartifact.runtime.sandbox import SandboxRuntime

    result = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(), Limits(runtime=SandboxRuntime(tmp_path / "none.sock"))
    )
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert (
        result.reason
        == "The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)"
    )


async def test_in_open_mode_the_code_node_waits_for_a_token_like_execute_command() -> None:
    result = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(),
        Limits(runtime=_Runtime(_outcome({})), code_blocked_in_open_mode=True),
    )
    assert (result.outcome, result.error_kind) == ("fail", "permission_denied")
    assert (
        result.reason
        == "Code nodes need OPENARTIFACT_API_TOKEN: the application is open without it"
    )


async def test_a_timeout_setting_out_of_range_fails_the_node_with_the_policy_message() -> None:
    result = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(timeout_seconds=9999),
        Limits(runtime=_Runtime(_outcome({}))),
    )
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == "The timeout must be 1 to 600 seconds"


async def test_the_output_of_the_script_is_cut_at_the_limit_of_the_node() -> None:
    runtime = _Runtime(_outcome({"output": "é" * 3000}))
    result = await EXECUTORS[NodeKind.SCRIPT].run(
        _node(output_limit_bytes=2048),
        Limits(runtime=runtime),
    )
    assert result.outcome == "pass" and result.output.endswith("[output truncated]")
    assert len(result.output.encode("utf-8")) < 2048 + 40


async def test_an_exception_in_the_script_fails_the_node_without_a_stack_of_the_application() -> (
    None
):
    envelope = {"ok": False, "error": {"type": "ValueError", "message": "bad row 3", "line": 12}}
    runtime = _Runtime(
        _outcome(
            envelope=envelope,
            exit_code=1,
            stdout=StreamOutput(
                head="Traceback (the lines of the script only):\n  line 12, in <module>: x\nValueError: bad row 3\n"
            ),
        )
    )
    result = await EXECUTORS[NodeKind.SCRIPT].run(_node(), Limits(runtime=runtime))
    assert (result.outcome, result.error_kind) == ("fail", "script_failed")
    assert result.reason == "The script raised ValueError: bad row 3 (line 12)"
    assert (
        "script_host" not in result.output
        and "site-packages" not in result.output
        and "openartifact" not in result.output
    )


# ── the settings, the menu and the API ───────────────────────────────


def test_the_code_node_is_in_the_menu_next_to_execute_command(client: TestClient) -> None:
    types = {t["kind"]: t for t in client.get("/api/node-types").json()}
    assert types["script"]["label"] == "Code" and types["code"]["label"] == "Execute Command"
    assert types["script"]["menu"]["group"] == types["code"]["menu"]["group"] == "Core"
    assert types["script"]["scopes"] == ["action"] and types["script"]["addable"] is True
    keys = [s["key"] for s in types["script"]["settings"]]
    assert keys == [
        "code",
        "description",
        "timeout_seconds",
        "output_limit_bytes",
        "on_failure",
        "retry",
    ]
    for absent in (
        "language",
        "secrets",
        "network",
        "workspace",
        "workspace_access",
        "read_only",
        "sets_variables",
    ):
        assert absent not in keys, f"a Code node has no setting '{absent}'"


@pytest.mark.parametrize(
    "bad",
    [
        {"language": "sh"},
        {"network": True},
        {"secrets": "API_KEY"},
        {"workspace": "repo"},
        {"timeout_seconds": 0},
        {"timeout_seconds": 601},
        {"timeout_seconds": "30"},
        {"timeout_seconds": True},
        {"output_limit_bytes": 10},
        {"code": 5},
        {"code": "x" * 20001},
        {"code": "a\x00b"},
        {"description": "d" * 1001},
    ],
)
def test_a_setting_the_code_node_does_not_have_or_a_value_out_of_range_is_refused(
    client: TestClient, bad: dict[str, Any]
) -> None:
    action = post(client, "/api/actions", name="A")
    node = post(client, f"{graph_url(action)}/nodes", kind="script")
    response = client.patch(f"{graph_url(action)}/nodes/{node['id']}", json={"config": bad})
    assert response.status_code == 422, response.text
    assert "x" * 50 not in response.text, "the code is not echoed"
    created = client.post(f"{graph_url(action)}/nodes", json={"kind": "script", "config": bad})
    assert created.status_code == 422


def test_the_settings_of_a_code_node_are_stored(client: TestClient) -> None:
    action = post(client, "/api/actions", name="A")
    node = post(client, f"{graph_url(action)}/nodes", kind="script")
    config = {
        "code": "result = {'output': 'x'}",
        "timeout_seconds": 12,
        "output_limit_bytes": 4096,
        "description": "d",
    }
    response = client.patch(f"{graph_url(action)}/nodes/{node['id']}", json={"config": config})
    assert response.status_code == 200, response.text
    assert response.json()["config"]["timeout_seconds"] == 12
    assert response.json()["config"]["code"] == config["code"]


def test_a_code_node_belongs_to_an_action_not_to_a_pipeline(client: TestClient) -> None:
    pipeline = post(client, "/api/pipelines", name="P")
    assert client.post(f"{graph_url(pipeline)}/nodes", json={"kind": "script"}).status_code == 422


def test_the_menu_marks_a_code_node_that_cannot_run_here(client: TestClient) -> None:
    """The test application has the unsandboxed runtime: a Code node cannot run there, and the menu says so."""
    types = {t["kind"]: t for t in client.get("/api/node-types").json()}
    assert types["script"]["unavailable"].startswith("The Code node runs only in the sandbox")


def test_the_menu_marks_a_switched_off_code_node_with_its_own_reason(
    migrated_settings: Any,
) -> None:
    from openartifact.app import _create_app

    settings = migrated_settings.model_copy(
        update={"code_scripts_enabled": False, "code_runtime": "sandbox"}
    )
    with TestClient(_create_app(settings)) as off:
        types = {t["kind"]: t for t in off.get("/api/node-types").json()}
    assert "OPENARTIFACT_CODE_SCRIPTS_ENABLED=false" in types["script"]["unavailable"]
    assert "unavailable" not in types["http"]


def test_on_with_the_runner_the_code_node_is_available(migrated_settings: Any) -> None:
    from openartifact.app import _create_app

    settings = migrated_settings.model_copy(update={"code_runtime": "sandbox"})
    assert settings.code_scripts_enabled is True, "the default is on"
    with TestClient(_create_app(settings)) as on:
        types = {t["kind"]: t for t in on.get("/api/node-types").json()}
    assert "unavailable" not in types["script"]


def test_the_agents_code_tool_is_not_touched(client: TestClient) -> None:
    types = {t["kind"]: t for t in client.get("/api/node-types").json()}
    keys = [s["key"] for s in types["code_tool"]["settings"]]
    assert "language" in keys and "secrets" in keys


# ── what the step shows of the files (until the work folder of card #232 exists) ──


def test_the_step_detail_shows_path_size_checksum_and_an_excerpt_of_each_file() -> None:
    import hashlib

    outcome = _outcome({"files": [{"path": "r/a.md", "content": "Hi ä\nline two"}]})
    result = interpret_script(outcome, 30, 256)
    raw = "Hi ä\nline two".encode()
    assert result.detail == {
        "files": [
            {
                "path": "r/a.md",
                "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "excerpt": "Hi ä\nline two",
            }
        ]
    }


def test_a_long_file_is_shown_cut_and_says_how_long_it_is() -> None:
    content = "x" * (DETAIL_EXCERPT_CHARS + 500)
    detail = files_detail([ResultFile("big.txt", content)])
    assert detail is not None
    shown = detail["files"][0]
    assert shown["excerpt"] == (
        "x" * DETAIL_EXCERPT_CHARS + f"\n[shortened, {len(content)} characters in total]"
    )
    assert shown["size"] == len(content), "the size is the file's, not the excerpt's"


def test_a_file_of_exactly_the_excerpt_length_is_not_marked() -> None:
    detail = files_detail([ResultFile("a.txt", "y" * DETAIL_EXCERPT_CHARS)])
    assert detail is not None and detail["files"][0]["excerpt"] == "y" * DETAIL_EXCERPT_CHARS


def test_many_files_together_stay_within_the_total_and_each_one_is_still_listed() -> None:
    files = [ResultFile(f"f{i}.txt", "z" * 5000) for i in range(MAX_FILES)]
    detail = files_detail(files)
    assert detail is not None
    shown = detail["files"]
    assert [f["path"] for f in shown] == [f.path for f in files]
    assert all(f["size"] == 5000 and len(f["sha256"]) == 64 for f in shown)
    text = sum(len(f["excerpt"].split("\n[shortened")[0]) for f in shown)
    assert text <= DETAIL_TOTAL_CHARS
    assert len(json.dumps(detail)) < 256 * 1024, "well under the step limit of a stored step"
    assert shown[-1]["excerpt"] == "\n[shortened, 5000 characters in total]", "no budget left"
    assert text == DETAIL_TOTAL_CHARS


def test_the_file_contents_are_not_in_the_data_of_the_run_context() -> None:
    result = interpret_script(
        _outcome({"data": {"n": 1}, "files": [{"path": "a.md", "content": "SECRET-LOOKING TEXT"}]}),
        30,
        256,
    )
    assert result.data is not None
    assert "SECRET-LOOKING TEXT" not in json.dumps(result.data)
    assert set(result.data["files"][0]) == {"path", "size", "sha256"}
    assert "SECRET-LOOKING TEXT" not in result.output


def test_a_result_without_files_has_no_detail() -> None:
    assert interpret_script(_outcome({"output": "x"}), 30, 256).detail is None
    assert interpret_script(_outcome({"files": []}), 30, 256).detail is None
    assert files_detail([]) is None


def test_a_failed_script_has_no_detail() -> None:
    bad = _outcome({"files": [{"path": "/abs", "content": "x"}]})
    result = interpret_script(bad, 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.detail is None


def test_the_stored_step_cuts_the_detail_to_the_step_limit_like_any_other_detail() -> None:
    from openartifact.engine.storage import cut_detail

    detail = files_detail([ResultFile("a.txt", "q" * DETAIL_EXCERPT_CHARS)])
    cut, count = cut_detail(detail, 100)
    assert count == 1 and cut["files"][0]["path"] == "a.txt"
    assert cut["files"][0]["excerpt"].startswith("q" * 100 + "\n[truncated: ")


# ── the files a script writes (ADR-118, "Files in the working directory") ──────────────────────


def _ok(result: Any, work_files: Any = None) -> JobOutcome:
    """The outcome of a passing script whose envelope the host wrote like this (``work_files`` left out when ``None``)."""
    envelope: dict[str, Any] = {"ok": True, "result": result}
    if work_files is not None:
        envelope["work_files"] = work_files
    return _outcome(envelope=envelope)


def _found(*files: tuple[str, str], problems: list[str] | None = None) -> dict[str, Any]:
    return {"files": [{"path": p, "content": c} for p, c in files], "problems": problems or []}


def test_the_host_hands_on_what_the_script_wrote_when_it_names_no_files(tmp_path: Path) -> None:
    code = (
        'with open("hello.txt", "w", encoding="utf-8") as f:\n    f.write("Hello World")\n'
        'print("done")\n'
    )
    exit_code, envelope, _ = _host(tmp_path, code)
    assert exit_code == 0
    assert envelope["work_files"] == _found(("hello.txt", "Hello World"))
    result = interpret_script(_outcome(envelope=envelope), 30, 256)
    assert result.outcome == "pass" and result.output == "printed\n", "the prints stay the output"
    assert result.files == [ResultFile("hello.txt", "Hello World")]
    assert result.data is not None
    [listed] = result.data["files"]
    assert (listed["path"], listed["size"]) == ("hello.txt", 11)
    assert "Hello World" not in json.dumps(result.data), "never the content in the context"
    assert result.detail is not None and result.detail["files"][0]["excerpt"] == "Hello World"


def test_nested_folders_and_unicode_paths_are_collected_with_slashes(tmp_path: Path) -> None:
    code = "open('Prüfbericht.md', 'w', encoding='utf-8').write('ä')\n"
    work = tmp_path / "work"
    (work / "a" / "b").mkdir(parents=True)
    (work / "a" / "b" / "c.txt").write_text("deep")
    (work / "a" / "top.txt").write_text("mid")
    exit_code, envelope, _ = _host(tmp_path, code)
    assert exit_code == 0
    assert envelope["work_files"] == _found(
        ("Prüfbericht.md", "ä"), ("a/b/c.txt", "deep"), ("a/top.txt", "mid")
    )
    assert [f.path for f in interpret_script(_outcome(envelope=envelope), 30, 256).files] == [
        "Prüfbericht.md",
        "a/b/c.txt",
        "a/top.txt",
    ]


def test_an_empty_folder_is_no_file(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "empty").mkdir()
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"] == _found()


def test_the_files_of_the_host_itself_are_not_in_the_working_directory(tmp_path: Path) -> None:
    _, envelope, _ = _host(tmp_path, "open('mine.txt', 'w').write('x')")
    assert (tmp_path / "script.py").exists() and (tmp_path / "context.json").exists()
    assert (tmp_path / "result.json").exists()
    assert [f["path"] for f in envelope["work_files"]["files"]] == ["mine.txt"], (
        "script, context and result file lie one level above the working directory"
    )


def test_the_job_entry_keeps_the_hosts_files_one_level_above_the_working_directory() -> None:
    assert job_entry.WORK_DIRECTORY == job_entry.JOB_DIRECTORY + "/work"
    for name in (job_entry.RESULT_FILE, job_entry.JOB_DIRECTORY + "/script.py"):
        assert not name.startswith(job_entry.WORK_DIRECTORY + "/")


# the rule: what the script names wins, completely


def test_without_a_result_the_working_directory_is_the_answer() -> None:
    result = interpret_script(_ok(None, _found(("a.txt", "A"))), 30, 256)
    assert result.outcome == "pass" and result.files == [ResultFile("a.txt", "A")]


def test_a_result_without_files_takes_the_working_directory_and_keeps_its_own_output() -> None:
    result = interpret_script(
        _ok({"output": "o", "data": {"k": 1}}, _found(("a.txt", "A"))), 30, 256
    )
    assert result.output == "o" and result.files == [ResultFile("a.txt", "A")]
    assert result.data is not None and result.data["k"] == 1


def test_only_the_files_named_in_the_result_count_when_it_names_some() -> None:
    named = {"files": [{"path": "fourth.txt", "content": "4"}]}
    found = _found(("a.txt", "1"), ("b.txt", "2"), ("c.txt", "3"))
    result = interpret_script(_ok(named, found), 30, 256)
    assert result.files == [ResultFile("fourth.txt", "4")], "the three written files are not added"


def test_an_empty_list_of_files_is_a_statement_and_no_file_is_taken() -> None:
    result = interpret_script(_ok({"files": []}, _found(("a.txt", "1"))), 30, 256)
    assert result.outcome == "pass" and result.files == [] and result.detail is None
    assert result.data is not None and result.data["files"] == []


def test_nothing_named_and_nothing_written_gives_no_files() -> None:
    result = interpret_script(_ok(None, _found()), 30, 256)
    assert result.outcome == "pass" and result.files == []


def test_the_host_does_not_even_look_when_the_result_names_files(tmp_path: Path) -> None:
    code = "open('x.txt', 'w').write('x')\nresult = {'files': []}\n"
    _, envelope, _ = _host(tmp_path, code)
    assert "work_files" not in envelope
    assert (tmp_path / "work" / "x.txt").exists()


def test_a_result_that_is_no_object_is_refused_as_before_and_the_files_do_not_save_it() -> None:
    result = interpret_script(_ok("text", _found(("a.txt", "A"))), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason == (
        "The result of the script does not fit: 'result' must be an object with output, data and files"
    )


# what the host reports it did not take


def test_a_binary_file_fails_the_step_with_the_list_of_violations(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "bin.dat").write_bytes(b"\xff\xfe\x00\x01")
    (work / "ok.txt").write_text("fine")
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["problems"] == [
        "The file 'bin.dat' is not UTF-8 text: version 1 takes text files only"
    ]
    result = interpret_script(_outcome(envelope=envelope), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason == (
        "The result of the script does not fit: The files in the working directory do not fit "
        "(delete what is not a result, or give 'files' in the result): "
        "(1) The file 'bin.dat' is not UTF-8 text: version 1 takes text files only"
    )
    assert result.files == []


def test_a_file_with_a_nul_character_is_no_text(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "n.txt").write_bytes(b"a\x00b")
    _, envelope, _ = _host(tmp_path, "pass")
    result = interpret_script(_outcome(envelope=envelope), 30, 256)
    assert result.reason is not None
    assert "(1) The content of 'n.txt' holds a NUL character: it is not text" in result.reason


def test_a_file_beyond_the_limit_is_not_read_and_refused(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "big.txt").write_text("a" * (MAX_FILE_BYTES + 1))
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["files"] == []
    assert envelope["work_files"]["problems"] == [
        f"The file 'big.txt' is {MAX_FILE_BYTES + 1} bytes, more than the 1024 KiB a file may have"
    ]


def test_a_file_exactly_at_the_limit_is_taken(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "edge.txt").write_text("a" * MAX_FILE_BYTES)
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["problems"] == []
    assert len(envelope["work_files"]["files"][0]["content"]) == MAX_FILE_BYTES


def test_files_beyond_the_total_stop_the_walk(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for i in range(6):  # six files of 1 MiB: the sixth is over 5 MiB together
        (work / f"f{i}.txt").write_text("a" * MAX_FILE_BYTES)
    _, envelope, _ = _host(tmp_path, "pass")
    assert len(envelope["work_files"]["files"]) == 5
    assert envelope["work_files"]["problems"] == [
        "The files together are more than the 5 MiB a result may have"
    ]
    result = interpret_script(_outcome(envelope=envelope), 30, 256)
    assert result.outcome == "fail" and result.reason is not None
    assert "(1) The files together are more than the 5 MiB a result may have" in result.reason


def test_more_than_fifty_files_stop_the_walk(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for i in range(MAX_FILES + 1):
        (work / f"f{i:03}.txt").write_text("x")
    _, envelope, _ = _host(tmp_path, "pass")
    assert len(envelope["work_files"]["files"]) == MAX_FILES
    assert envelope["work_files"]["problems"] == [
        f"More than {MAX_FILES} files are in the working directory"
    ]
    result = interpret_script(_outcome(envelope=envelope), 30, 256)
    assert result.reason is not None and "(1) More than 50 files" in result.reason


def test_fifty_files_exactly_are_taken(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for i in range(MAX_FILES):
        (work / f"f{i:03}.txt").write_text("x")
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["problems"] == []
    assert len(interpret_script(_outcome(envelope=envelope), 30, 256).files) == MAX_FILES


def test_a_folder_tree_deeper_than_the_limit_is_not_walked_and_named(tmp_path: Path) -> None:
    deep = tmp_path / "work"
    for name in "abcdefghi":  # nine folders
        deep = deep / name
    deep.mkdir(parents=True)
    (deep / "x.txt").write_text("x")
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["files"] == []
    assert (
        envelope["work_files"]["problems"]
        == [
            "'a/b/c/d/e/f/g/h' is nested deeper than 8 folders"  # a folder of 8 names can only hold a 9th
        ]
    )


def test_a_link_in_the_working_directory_is_refused_and_never_followed(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    secret = tmp_path / "script.py"  # the host's own file, one level above
    (work / "peek.txt").symlink_to(secret)
    (work / "etc.txt").symlink_to("/etc/passwd")
    (work / "up").symlink_to(tmp_path)
    _, envelope, _ = _host(tmp_path, "pass")
    assert envelope["work_files"]["files"] == []
    assert envelope["work_files"]["problems"] == [
        "'etc.txt' is a link: links are not followed, write a file",
        "'peek.txt' is a link: links are not followed, write a file",
        "'up' is a link: links are not followed, write a file",
    ]
    assert "root:" not in json.dumps(envelope)


def test_a_pipe_in_the_working_directory_is_refused_and_does_not_hold_the_host(
    tmp_path: Path,
) -> None:
    import os

    work = tmp_path / "work"
    work.mkdir()
    os.mkfifo(work / "pipe")
    exit_code, envelope, _ = _host(
        tmp_path, "pass"
    )  # the helper's timeout of 60 s is the proof it did not wait
    assert exit_code == 0
    assert envelope["work_files"] == _found(
        problems=["'pipe' is no regular file (a pipe, socket or device)"]
    )


def test_a_folder_of_endless_names_is_given_up() -> None:
    assert script_host.MAX_COLLECT_ENTRIES >= MAX_FILES, "the walk may look at more than it takes"


def test_the_walk_gives_up_after_its_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for i in range(30):
        (work / f"d{i:02}").mkdir()
    monkeypatch.setattr(script_host, "MAX_COLLECT_ENTRIES", 10)
    found = script_host.collect_work_files(str(work))
    assert found["files"] == []
    assert found["problems"] == ["The working directory has more than 10 entries"]


def test_the_problems_are_bounded(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for i in range(40):
        (work / f"b{i:02}.bin").write_bytes(b"\xff")
    found = script_host.collect_work_files(str(work))
    assert len(found["problems"]) == script_host.MAX_COLLECT_PROBLEMS


# the application checks again, whatever the host says


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/etc/passwd", "is absolute"),
        ("../up.txt", "empty, '.' or '..' part"),
        ("a\\b.txt", "holds a backslash"),
        ("C:x.txt", "is absolute"),
        ("a/./b.txt", "empty, '.' or '..' part"),
        ("x" * 201, "is longer than 200 characters"),
        ("a;b.txt", "holds a character that is not allowed"),
        ("/".join("d" * 3 for _ in range(9)), "nested deeper than 8 folders"),
    ],
)
def test_the_application_refuses_a_forged_path_in_the_collected_files(
    path: str, message: str
) -> None:
    result = interpret_script(_ok(None, _found((path, "x"))), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason is not None and message in result.reason
    assert result.reason.startswith(
        "The result of the script does not fit: The files in the working directory do not fit"
    )


def test_the_application_refuses_what_a_forged_host_sends_beyond_every_limit() -> None:
    many = _found(*[(f"f{i}.txt", "x") for i in range(MAX_FILES + 1)])
    result = interpret_script(_ok(None, many), 30, 256)
    assert result.reason is not None and "(1) More than 50 files" in result.reason
    big = _found(("big.txt", "a" * (MAX_FILE_BYTES + 1)))
    result = interpret_script(_ok(None, big), 30, 256)
    assert result.reason is not None and "(1) The file 'big.txt' is 1048577 bytes" in result.reason
    together = _found(*[(f"f{i}.txt", "a" * MAX_FILE_BYTES) for i in range(6)])
    result = interpret_script(_ok(None, together), 30, 256)
    assert result.reason is not None
    assert "(1) The files together are more than the 5 MiB" in result.reason
    assert MAX_TOTAL_BYTES == 5 * 1024 * 1024


def test_the_application_refuses_binary_forged_by_the_host() -> None:
    forged = _found(("n.txt", "a\x00b"), ("s.txt", "\ud800"))
    result = interpret_script(_ok(None, forged), 30, 256)
    assert result.reason is not None
    assert "(1) The content of 'n.txt' holds a NUL character: it is not text" in result.reason
    assert "(2) The content of 's.txt' is not valid Unicode text" in result.reason


def test_the_application_refuses_double_paths_by_case_and_a_file_that_is_also_a_folder() -> None:
    forged = _found(("A.txt", "1"), ("a.TXT", "2"), ("d", "3"), ("d/x.txt", "4"))
    result = interpret_script(_ok(None, forged), 30, 256)
    assert result.reason is not None
    assert "(1) The path 'a.TXT' is used twice (case does not tell paths apart)" in result.reason
    assert "(2) The path 'd/x.txt' is both a file and a folder" in result.reason


def test_the_violations_are_listed_and_the_list_is_bounded() -> None:
    forged = _found(*[(f"../{i}", "x") for i in range(14)])
    result = interpret_script(_ok(None, forged), 30, 256)
    assert result.reason is not None
    assert "(10)" in result.reason and "(11)" not in result.reason
    assert result.reason.endswith("; and 4 more")


@pytest.mark.parametrize(
    "forged",
    [
        "files",
        {"files": []},
        {"files": "x", "problems": []},
        {"files": [], "problems": "x"},
        {"files": [], "problems": [], "extra": 1},
        {"files": [{"path": "a.txt"}], "problems": []},
        {"files": [["a.txt", "x"]], "problems": []},
    ],
)
def test_a_forged_shape_of_the_collected_files_is_a_failure_not_a_crash(forged: Any) -> None:
    result = interpret_script(_ok(None, forged), 30, 256)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason is not None and result.reason.startswith(
        "The result of the script does not fit"
    )


def test_a_host_that_sends_a_problem_fails_the_step_whatever_the_files_are() -> None:
    forged = _found(
        ("ok.txt", "x"), problems=["'x' is a link: links are not followed, write a file"]
    )
    result = interpret_script(_ok(None, forged), 30, 256)
    assert result.outcome == "fail" and result.files == []
    assert result.reason is not None and "(1) 'x' is a link" in result.reason


def test_a_host_that_sends_files_next_to_an_explicit_empty_list_changes_nothing() -> None:
    result = interpret_script(_ok({"files": []}, _found(("../evil", "x"))), 30, 256)
    assert result.outcome == "pass" and result.files == [], "what the script named is all there is"
