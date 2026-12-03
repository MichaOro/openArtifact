"""The safety net of the test fixtures: a connection a test leaves open is named after that test.

``clean_engine`` collects garbage after every test so that a leaked aiosqlite connection warns (and,
with ``filterwarnings = error``, fails) in the test that leaked it, not in a random later one. The
collection is made cheap with ``gc.freeze()`` (see ``_settled_heap`` in ``conftest.py``); these tests
prove that the check still names the culprit. Each runs a second pytest in a child process, with the
fixtures of this repository and the warning filter of ``pyproject.toml``, over small test files that
leave a connection open on purpose (the canary).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

from openartifact.database import Base
from tests.conftest import forget_framework_caches
from tests.helpers import make_task

REPO = Path(__file__).resolve().parent.parent

#: The fixtures under test, used by the child run exactly as ``tests/conftest.py`` defines them.
CONFTEST = "from tests.conftest import _settled_heap, clean_engine  # noqa: F401\n"

#: A connection left open inside a reference cycle: only a garbage collection finds it (a plain
#: ``del`` would close it by reference counting), the way a connection held by an object graph is found.
LEAK = """
import asyncio

import aiosqlite


class Holder:
    pass


def leave_a_connection_open():
    async def open_it():
        holder = Holder()
        holder.me = holder
        connection = aiosqlite.connect(":memory:")
        # the warning (an error here) stops the destructor before it can stop the worker thread: a daemon
        # thread lets the child process end instead of waiting for it
        connection._thread.daemon = True
        holder.connection = await connection

    asyncio.run(open_it())
"""


def run_child(tmp_path: Path, files: dict[str, str]) -> tuple[int, str]:
    """Run pytest in a child process over ``files`` (name -> source); return its exit code and its report."""
    warning_filters = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pytest"][
        "ini_options"
    ]["filterwarnings"]
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nfilterwarnings =\n" + "".join(f"    {f}\n" for f in warning_filters)
    )
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "leak.py").write_text(LEAK)
    for name, source in files.items():
        (tmp_path / name).write_text(source)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OPENARTIFACT_")}
    env["PYTHONPATH"] = os.pathsep.join([str(REPO), str(tmp_path)])
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA", "-o", "addopts="],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done.returncode, done.stdout + done.stderr


def outcome_lines(report: str) -> dict[str, str]:
    """The ``-rA`` summary: node id -> its worst outcome (ERROR over FAILED over PASSED), setup, call and teardown together."""
    worst = {"PASSED": 0, "FAILED": 1, "ERROR": 2}
    lines: dict[str, str] = {}
    for line in report.splitlines():
        word, _, rest = line.partition(" ")
        if word in worst:
            node_id = rest.split(" - ")[0]
            if worst[word] >= worst.get(lines.get(node_id, "PASSED"), 0):
                lines[node_id] = word
    return lines


def test_a_clean_child_run_passes(tmp_path: Path) -> None:
    """The control: the same child run without a leak is green, so a red run below is caused by the leak."""
    code, report = run_child(
        tmp_path,
        {"test_clean.py": "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n"},
    )
    assert code == 0, report
    assert outcome_lines(report) == {
        "test_clean.py::test_one": "PASSED",
        "test_clean.py::test_two": "PASSED",
    }


def test_a_connection_left_open_is_named_in_the_test_that_left_it(tmp_path: Path) -> None:
    code, report = run_child(
        tmp_path,
        {
            "test_leaky.py": (
                "from leak import leave_a_connection_open\n\n\n"
                "def test_before():\n    pass\n\n\n"
                "def test_leaves_a_connection_open():\n    leave_a_connection_open()\n\n\n"
                "def test_after():\n    pass\n"
            )
        },
    )
    results = outcome_lines(report)
    assert code != 0, report
    assert results["test_leaky.py::test_before"] == "PASSED", report
    assert results["test_leaky.py::test_leaves_a_connection_open"] == "ERROR", report
    assert results["test_leaky.py::test_after"] == "PASSED", report
    assert "was deleted before being closed" in report, report


def test_a_connection_left_open_by_the_last_test_of_a_module_is_named_there(
    tmp_path: Path,
) -> None:
    """The collection at the end of a module (``_settled_heap``) must not be where a leak goes unseen."""
    code, report = run_child(
        tmp_path,
        {
            "test_a_leaky.py": (
                "from leak import leave_a_connection_open\n\n\n"
                "def test_leaves_a_connection_open():\n    leave_a_connection_open()\n"
            ),
            "test_b_innocent.py": "def test_innocent():\n    pass\n",
        },
    )
    results = outcome_lines(report)
    assert code != 0, report
    assert results["test_a_leaky.py::test_leaves_a_connection_open"] == "ERROR", report
    assert results["test_b_innocent.py::test_innocent"] == "PASSED", report


def test_a_connection_that_dies_in_a_later_module_is_still_an_error(tmp_path: Path) -> None:
    """A connection that is still referenced when a module ends is frozen with the rest of the heap.

    It is not lost when it becomes garbage later: the collection at the end of the module in which it
    dies finds it, so the run is red and the report names the module's test (not an earlier, innocent one).
    """
    code, report = run_child(
        tmp_path,
        {
            "test_a_holds.py": (
                "import builtins\n\n"
                "from leak import leave_a_connection_open\n\n\n"
                "def test_keeps_a_connection_open_beyond_its_module():\n"
                "    leave_a_connection_open()\n"
                "    builtins.held = [c for c in __import__('gc').get_objects()"
                " if type(c).__name__ == 'Holder']\n"
            ),
            "test_b_lets_go.py": (
                "import builtins\n\n\ndef test_lets_it_go():\n    builtins.held.clear()\n"
            ),
        },
    )
    results = outcome_lines(report)
    assert code != 0, report
    assert results["test_a_holds.py::test_keeps_a_connection_open_beyond_its_module"] == "PASSED", (
        report
    )
    assert results["test_b_lets_go.py::test_lets_it_go"] == "ERROR", report


def test_the_framework_caches_are_emptied(client: TestClient) -> None:
    """``forget_framework_caches`` empties what FastAPI and SQLAlchemy keep of finished applications (and is not a no-op)."""
    from fastapi.dependencies import models

    caches = [
        getattr(models, name)
        for name in (
            "_is_gen_callable_cached",
            "_is_async_gen_callable_cached",
            "_is_coroutine_callable_cached",
        )
    ]
    make_task(client)  # the ORM compiles an insert for the mapper of the task
    held = sum(len(mapper._compiled_cache) for mapper in Base.registry.mappers)
    assert held > 0, "a flush fills the compiled caches of the mappers"
    assert all(cache.cache_info().currsize > 0 for cache in caches), "an application fills them"
    forget_framework_caches()
    assert [cache.cache_info().currsize for cache in caches] == [0, 0, 0]
    assert sum(len(mapper._compiled_cache) for mapper in Base.registry.mappers) == 0
