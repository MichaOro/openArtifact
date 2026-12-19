"""tools/test_changed.py and tools/test_map.py: the quick run chooses the tests of the changed files (card #440); the map is
tests/coverage_map.json.

The choice must never leave out a test that the change can affect. These tests build small git repositories with a
hand-written coverage map and prove each rule of the choice and each safety net on them: a function selects the test
files that ran it and not those that ran another; a constant, an unknown function, an unmapped file, a central file and a
kind of file the tool does not know widen the choice; a changed test always runs itself; unstaged changes and new files
count; a locale file, a template and a static file the assets golden samples choose the goldens that hash them. The last block
checks the real repository: the central files and the goldens the net names exist, so a rename cannot silently void it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _load(name: str, file: str) -> Any:
    sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(name, _TOOLS / file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tool = _load("quick_run_tool", "test_changed.py")
mapper = _load("quick_run_map", "test_map.py")

ALPHA = """\
LIMIT = 3


def first(x):
    return x + LIMIT


def second(x):
    return x * 2


class Box:
    kind = "box"

    def open(self):
        return self.kind
"""

FILES = {
    "openartifact/__init__.py": "",
    "openartifact/svc/__init__.py": "",
    "openartifact/svc/alpha.py": ALPHA,
    "openartifact/svc/beta.py": "def gamma_function_long(x):\n    return x - 1\n",
    "openartifact/lonely/__init__.py": "",
    "openartifact/lonely/solo.py": "def solo_thing(x):\n    return x\n",
    "openartifact/database.py": "def connect():\n    return 1\n",
    "openartifact/app.py": "def build():\n    return 1\n",
    "openartifact/graph/__init__.py": "",
    "openartifact/graph/nodes/agent.yaml": "kind: agent\n",
    "openartifact/ui/forms/agent.yaml": "title: Agent\n",
    "openartifact/web/__init__.py": "",
    "openartifact/web/routes.py": (
        "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\n"
        '@router.get("/widgets")\ndef widgets_page():\n    return render("widgets.html")\n\n\n'
        '@router.get("/")\ndef index():\n    return render("index.html")\n'
    ),
    "openartifact/templates/base.html": "<html>{% block c %}{% endblock %}</html>\n",
    "openartifact/templates/index.html": '{% extends "base.html" %}\n',
    "openartifact/templates/widgets.html": (
        '{% extends "base.html" %}<script type="module" src="/static/js/widgets/page.js"></script>\n'
    ),
    "openartifact/static/js/widgets/page.js": 'import { size } from "./model.js";\nexport const run = size;\n',
    "openartifact/static/js/widgets/model.js": "export const size = 3; // widget-size\n",
    "openartifact/static/css/miscellaneous.css": ".box { color: red; }\n",
    "openartifact/static/js/other.js": "export const other = 1;\n",
    "alembic/versions/0001_init.py": "revision = '0001'\n",
    "tests/__init__.py": "",
    "tests/conftest.py": "import pytest\n",
    "tests/helpers.py": "def build():\n    return 1\n",
    "tests/alpha_support.py": "from openartifact.svc import alpha\n",
    "tests/test_first_things.py": "from openartifact.svc.alpha import first\n\n\ndef test_first():\n    assert first(1) == 4\n",
    "tests/test_extras.py": "def test_more():\n    assert True\n",
    "tests/test_beta.py": "def test_beta(client):\n    assert client\n",
    "tests/test_uses_support.py": "from tests.alpha_support import alpha\n\n\ndef test_x():\n    assert alpha\n",
    "tests/test_forms.py": "def test_forms():\n    assert True\n",
    "tests/test_rules.py": "def test_rules():\n    assert True\n",
    "tests/test_unrelated.py": "def test_unrelated():\n    assert True\n",
    "tests/js/widget.test.mjs": 'import { size } from "../../openartifact/static/js/widgets/model.js";\n',
    "tests/e2e/__init__.py": "",
    "tests/e2e/conftest.py": "",
    "tests/e2e/helpers.py": "",
    "tests/e2e/test_widgets.py": 'def test_w(page):\n    page.goto("/widgets")\n    page.locator(".widget-size")\n',
    "tests/e2e/test_board.py": "def test_board(page):\n    pass\n",
    "tests/e2e/test_dialog.py": "def test_dialog(page):\n    pass\n",
    "tests/e2e/test_layout.py": "def test_layout(page):\n    pass\n",
    "tests/e2e/test_miscellaneous.py": "def test_misc(page):\n    pass\n",
}


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _sha(root: Path, rel: str) -> str:
    return hashlib.sha1((root / rel).read_bytes()).hexdigest()[:12]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository of the shape of the real one, committed, with a coverage map that says: test_alpha ran `first`,
    test_extras ran `second`, test_beta ran `gamma_function_long`, test_rules and test_uses_support ran nothing mapped."""
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, FILES)
    tests = sorted(p for p in FILES if p.startswith("tests/test_"))
    names = [t for t in tests if "/e2e/" not in t]
    index = {n: i for i, n in enumerate(names)}
    data = {
        "commit": "abc1234",
        "built": "2026-12-03",
        "tests": [{"path": n, "sha1": _sha(root, n), "exit": 0, "seconds": 1.0} for n in names],
        "sets": [
            [index["tests/test_first_things.py"]],
            [index["tests/test_extras.py"]],
            [index["tests/test_beta.py"]],
        ],
        "functions": {
            "openartifact/svc/alpha.py": {"first": 0, "second": 1, "Box.open": 1},
            "openartifact/svc/beta.py": {"gamma_function_long": 2},
        },
    }
    (root / "tests" / "coverage_map.json").write_text(json.dumps(data), encoding="utf-8")
    shards = {
        "groups": {
            "rules": {
                "blocks": 1,
                "files": {
                    "tests/test_rules.py": {
                        "tests": 1,
                        "seconds": 1.0,
                        "basis": "measured",
                        "block": 1,
                    }
                },
            },
            "python": {"blocks": 1, "files": {}},
            "e2e": {"blocks": 1, "files": {}},
        }
    }
    (root / "tests" / "ci_shards.json").write_text(json.dumps(shards), encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    monkeypatch.setattr(tool, "ROOT", root)
    monkeypatch.setattr(tool, "MAP_FILE", root / "tests" / "coverage_map.json")
    monkeypatch.setattr(tool.shard_tests, "ROOT", root)
    return root


def _choose(root: Path, base: str = "HEAD", narrow: bool = False) -> Any:
    changes = tool.changes_since(base)
    selector = tool.Selector(
        tool.Reader(), tool.CoverageMap.load(), base_reader=tool.Reader(base), narrow=narrow
    )
    return selector.choose(changes), selector


def _edit(root: Path, rel: str, old: str, new: str) -> None:
    path = root / rel
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


# ── the diff ─────────────────────────────────────────────────────────────────


def test_unstaged_staged_and_new_files_are_all_changes(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return x * 2", "return x * 3")  # unstaged
    _edit(repo, "openartifact/svc/beta.py", "x - 1", "x - 2")
    _git(repo, "add", "openartifact/svc/beta.py")  # staged
    _write(repo, {"tests/test_new.py": "def test_new():\n    assert True\n"})  # untracked
    paths = {c.path for c in tool.changes_since("HEAD")}
    assert paths == {"openartifact/svc/alpha.py", "openartifact/svc/beta.py", "tests/test_new.py"}


def test_the_lines_of_a_hunk_are_the_lines_of_the_new_text(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return x * 2", "return x * 3")
    (change,) = tool.changes_since("HEAD")
    assert change.lines == {9}  # the line of `return x * 3` in the new file
    assert change.added == ["    return x * 3"] and change.removed == ["    return x * 2"]


def test_the_default_base_is_the_merge_base_with_main(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, {"tests/test_new.py": "def test_new():\n    assert True\n"})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feature work")
    assert tool.default_base() == _git(repo, "rev-parse", "main").strip()
    assert {c.path for c in tool.changes_since(tool.default_base())} == {"tests/test_new.py"}


# ── the map: functions, not files ────────────────────────────────────────────


def test_a_changed_function_chooses_the_tests_that_ran_it_and_not_those_that_ran_another(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    choice, _ = _choose(repo)
    assert "tests/test_first_things.py" in choice.python
    assert "tests/test_extras.py" not in choice.python  # ran `second`, not `first`
    assert not choice.everything


def test_a_method_is_found_by_its_class_and_name(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return self.kind", "return self.kind + '!'")
    choice, _ = _choose(repo)
    assert (
        "tests/test_extras.py" in choice.python
        and "tests/test_first_things.py" not in choice.python
    )
    assert any("Box.open" in why for _, why, _, _ in choice.reasons)


def test_a_constant_outside_every_function_chooses_the_tests_of_the_functions_that_use_it(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3", "LIMIT = 4")
    choice, _ = _choose(repo)
    assert "tests/test_first_things.py" in choice.python  # `first` reads LIMIT
    assert "tests/test_extras.py" not in choice.python  # `second` and `Box.open` do not
    assert any("module level: LIMIT" in why for _, why, _, _ in choice.reasons)


def test_a_statement_that_runs_at_import_chooses_all_tests_that_ran_anything_of_the_file(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3\n", "LIMIT = 3\nif LIMIT:\n    EXTRA = 1\n")
    choice, _ = _choose(repo)
    assert {"tests/test_first_things.py", "tests/test_extras.py"} <= choice.python
    assert "tests/test_beta.py" not in choice.python
    assert any("runs at import" in why for _, why, _, _ in choice.reasons)


def test_a_new_module_level_name_cannot_be_used_by_code_that_did_not_change(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3\n", "LIMIT = 3\nNEW_CONSTANT_NAME = 1\n")
    choice, _ = _choose(repo)
    assert choice.python == set()
    assert any("a new name cannot be used" in line for line in choice.ignored)


def test_an_import_that_only_grows_does_not_choose_the_functions_that_use_the_old_names(
    repo: Path,
) -> None:
    _write(
        repo,
        {
            "openartifact/svc/gamma.py": "from typing import Any\n\n\ndef used(x: Any) -> Any:\n    return x\n"
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "gamma")
    data = json.loads((repo / "tests" / "coverage_map.json").read_text())
    data["functions"]["openartifact/svc/gamma.py"] = {"used": 2}
    (repo / "tests" / "coverage_map.json").write_text(json.dumps(data), encoding="utf-8")
    _edit(
        repo,
        "openartifact/svc/gamma.py",
        "from typing import Any",
        "from typing import Any, Callable",
    )
    choice, _ = _choose(repo)
    assert not choice.python & {"tests/test_beta.py"}


def test_a_removed_module_level_name_chooses_the_functions_that_used_it(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3\n\n\n", "LIMIT = 3\nOTHER = 1\n\n\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "other")
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3\n", "")
    choice, _ = _choose(repo)
    assert "tests/test_first_things.py" in choice.python  # `first` read LIMIT


def test_a_constant_chooses_the_tests_of_a_function_of_another_file_that_imports_it(
    repo: Path,
) -> None:
    _write(
        repo,
        {
            "openartifact/svc/user.py": "from openartifact.svc.alpha import LIMIT\n\n\ndef use_limit():\n    return LIMIT\n"
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a user of the constant")
    data = json.loads((repo / "tests" / "coverage_map.json").read_text())
    data["functions"]["openartifact/svc/user.py"] = {"use_limit": 2}  # test_beta ran it
    (repo / "tests" / "coverage_map.json").write_text(json.dumps(data), encoding="utf-8")
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3", "LIMIT = 4")
    choice, _ = _choose(repo)
    assert {"tests/test_first_things.py", "tests/test_beta.py"} <= choice.python


def _make_ubiquitous(repo: Path) -> None:
    """`first` ran in four of the seven test files: the startup path of the application in this small repository."""
    data = json.loads((repo / "tests" / "coverage_map.json").read_text())
    names = [t["path"] for t in data["tests"]]
    data["sets"].append(
        [
            names.index(n)
            for n in names
            if n not in ("tests/test_rules.py", "tests/test_unrelated.py", "tests/test_forms.py")
        ]
    )
    data["functions"]["openartifact/svc/alpha.py"]["first"] = len(data["sets"]) - 1
    (repo / "tests" / "coverage_map.json").write_text(json.dumps(data), encoding="utf-8")


def test_a_function_that_most_test_files_run_chooses_all_of_them_by_default(repo: Path) -> None:
    _make_ubiquitous(repo)
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    choice, _ = _choose(repo)
    assert {
        "tests/test_beta.py",
        "tests/test_extras.py",
        "tests/test_first_things.py",
    } <= choice.python


def test_narrow_keeps_only_the_tests_that_name_a_function_most_test_files_run_and_says_so(
    repo: Path,
) -> None:
    _make_ubiquitous(repo)
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    choice, _ = _choose(repo, narrow=True)
    assert "tests/test_beta.py" not in choice.python and "tests/test_extras.py" not in choice.python
    assert "tests/test_first_things.py" in choice.python  # it carries the module path in its text
    assert any("NARROWED" in why for _, why, _, _ in choice.reasons)
    assert any("run the full set before a PR" in note for note in choice.notes)


def test_a_changed_signature_belongs_to_its_function(repo: Path) -> None:
    """A changed signature belongs to its function (decorators and `def` line included): `second` is in the map, so its
    tests run and those of `first` do not."""
    _edit(repo, "openartifact/svc/alpha.py", "def second(x):", "def second(x, y=0):")
    choice, _ = _choose(repo)
    assert (
        "tests/test_extras.py" in choice.python
        and "tests/test_first_things.py" not in choice.python
    )


def test_a_function_that_is_new_in_the_diff_does_not_widen_to_the_file(repo: Path) -> None:
    _write(
        repo,
        {
            "openartifact/svc/beta.py": "def gamma_function_long(x):\n    return x - 1\n\n\ndef brand_new_thing(x):\n    return x\n"
        },
    )
    choice, _ = _choose(repo)
    reasons = [why for path, why, _, _ in choice.reasons if path == "openartifact/svc/beta.py"]
    assert reasons and "file level" not in reasons[0]


def test_a_function_that_existed_but_is_not_in_the_map_widens_to_the_file(repo: Path) -> None:
    """The map was built before the function existed (or no test ran it): the file's tests run, never nothing."""
    _write(repo, {"openartifact/svc/alpha.py": ALPHA + "\n\ndef unmapped(x):\n    return x\n"})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a function the map does not have")
    _edit(
        repo,
        "openartifact/svc/alpha.py",
        "def unmapped(x):\n    return x",
        "def unmapped(x):\n    return x + 1",
    )
    choice, _ = _choose(repo)
    assert {"tests/test_first_things.py", "tests/test_extras.py"} <= choice.python
    assert any("not in the map" in why for _, why, _, _ in choice.reasons)


def test_a_comment_or_blank_line_change_selects_nothing_and_says_so(repo: Path) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "LIMIT = 3\n", "LIMIT = 3\n# a note\n")
    choice, _ = _choose(repo)
    assert choice.python == set()
    assert any("only comments" in line for line in choice.ignored)


# ── imports, names, conventions ──────────────────────────────────────────────


def test_a_module_the_map_does_not_know_is_found_by_the_tests_that_import_it(repo: Path) -> None:
    _write(
        repo,
        {
            "tests/test_solo.py": "from openartifact.lonely.solo import solo_thing\n\n\ndef test_s():\n    assert solo_thing(1) == 1\n"
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a test for solo")
    _edit(repo, "openartifact/lonely/solo.py", "return x", "return x + 0")
    choice, _ = _choose(repo)
    assert choice.python == {"tests/test_solo.py"}
    assert not choice.everything


def test_a_file_name_convention_finds_the_tests_of_that_name(repo: Path) -> None:
    _edit(repo, "openartifact/svc/beta.py", "return x - 1", "return x - 3")
    choice, _ = _choose(repo)
    assert "tests/test_beta.py" in choice.python  # the map, and the name test_beta*.py


def test_a_test_that_names_a_changed_function_is_chosen_even_when_the_map_does_not_link_them(
    repo: Path,
) -> None:
    _write(
        repo,
        {
            "tests/test_names.py": "def test_x():\n    assert 'gamma_function_long' in 'gamma_function_long'\n"
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a test that names a function")
    _edit(repo, "openartifact/svc/beta.py", "return x - 1", "return x - 3")
    choice, _ = _choose(repo)
    assert "tests/test_names.py" in choice.python


def test_a_test_newer_than_the_map_that_imports_the_module_is_chosen(repo: Path) -> None:
    """The map has no row for this test (it was written after the map): it is chosen by its import, not left out."""
    _write(
        repo,
        {
            "tests/test_late.py": "from openartifact.svc.alpha import second\n\n\ndef test_l():\n    assert second(1) == 2\n"
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a test the map does not know")
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    choice, _ = _choose(repo)
    assert "tests/test_late.py" in choice.python


# ── tests are changes too ────────────────────────────────────────────────────


def test_a_changed_test_file_runs_itself_and_nothing_else_is_added(repo: Path) -> None:
    _edit(repo, "tests/test_rules.py", "assert True", "assert 1 == 1")
    choice, _ = _choose(repo)
    assert choice.python == {"tests/test_rules.py"} and choice.e2e == set()


def test_a_changed_browser_test_runs_itself_as_a_browser_test(repo: Path) -> None:
    _edit(repo, "tests/e2e/test_miscellaneous.py", "pass", "assert True")
    choice, _ = _choose(repo)
    assert choice.e2e == {"tests/e2e/test_miscellaneous.py"} and choice.python == set()


def test_a_support_module_runs_the_tests_that_import_it_through_other_support_modules(
    repo: Path,
) -> None:
    _edit(repo, "tests/alpha_support.py", "alpha", "alpha as renamed")
    choice, _ = _choose(repo)
    assert choice.python == {"tests/test_uses_support.py"}


def test_a_deleted_test_file_is_reported_and_chooses_nothing(repo: Path) -> None:
    (repo / "tests" / "test_unrelated.py").unlink()
    choice, _ = _choose(repo)
    assert choice.python == set()
    assert any("deleted test file" in line for line in choice.ignored)


# ── the safety nets ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path, old, new",
    [
        ("tests/conftest.py", "import pytest", "import pytest  # x"),
        ("tests/helpers.py", "return 1", "return 2"),
        ("openartifact/database.py", "return 1", "return 2"),
        ("openartifact/app.py", "return 1", "return 2"),
        ("alembic/versions/0001_init.py", "'0001'", "'0002'"),
        ("openartifact/graph/nodes/agent.yaml", "agent", "agent2"),
    ],
)
def test_a_central_file_chooses_all_tests(repo: Path, path: str, old: str, new: str) -> None:
    _edit(repo, path, old, new)
    choice, sel = _choose(repo)
    assert choice.everything
    assert choice.python == set(sel.all_python) and choice.e2e == set(sel.all_e2e)
    assert any("central file" in why for p, why, _, _ in choice.reasons if p == path)


def test_a_source_file_without_any_connection_chooses_its_package_and_then_every_python_test(
    repo: Path,
) -> None:
    """solo.py: no map entry, no test imports or names it, no test carries its name. `lonely/` has no other file the map
    knows, so the net falls through to all Python tests, never to none."""
    _edit(repo, "openartifact/lonely/solo.py", "return x", "return x + 0")
    choice, sel = _choose(repo)
    assert choice.everything
    assert choice.python == set(sel.all_python)
    assert any("safety net" in why for _, why, _, _ in choice.reasons)


def test_an_unmapped_file_widens_to_its_package_when_the_package_has_mapped_files(
    repo: Path,
) -> None:
    _write(repo, {"openartifact/svc/gamma.py": "def delta_fn(x):\n    return x\n"})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a module without a test")
    _edit(repo, "openartifact/svc/gamma.py", "return x", "return x + 0")
    choice, sel = _choose(repo)
    assert not choice.everything
    assert {
        "tests/test_first_things.py",
        "tests/test_extras.py",
        "tests/test_beta.py",
    } <= choice.python
    assert choice.python < set(sel.all_python)
    assert any("widened to its package" in line for line in choice.notes)


def test_a_kind_of_file_the_tool_does_not_know_chooses_all_tests(repo: Path) -> None:
    _write(repo, {"openartifact/static/logo.bin": "x"})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "logo")
    # a path under the package that is neither Python, nor web, nor a translation
    (repo / "openartifact" / "payload.dat").write_text("1", encoding="utf-8")
    choice, _ = _choose(repo)
    assert choice.everything
    assert any("does not know" in why for _, why, _, _ in choice.reasons)


def test_a_form_manifest_chooses_the_form_tests_and_the_rule_tests_not_everything(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/ui/forms/agent.yaml", "Agent", "Agent two")
    choice, _ = _choose(repo)
    assert not choice.everything
    assert {"tests/test_forms.py", "tests/test_rules.py"} <= choice.python
    assert "tests/test_unrelated.py" not in choice.python


def test_a_workflow_chooses_the_rule_tests_not_everything(repo: Path) -> None:
    _write(repo, {".github/workflows/ci.yml": "name: ci\n"})
    choice, _ = _choose(repo)
    assert not choice.everything
    assert "tests/test_rules.py" in choice.python


def test_the_choice_of_a_central_file_is_not_narrowed_by_the_other_files(repo: Path) -> None:
    _edit(repo, "openartifact/svc/beta.py", "return x - 1", "return x - 2")
    _edit(repo, "tests/helpers.py", "return 1", "return 2")
    choice, sel = _choose(repo)
    assert choice.python == set(sel.all_python)


def test_a_broken_python_file_chooses_all_tests(repo: Path) -> None:
    (repo / "openartifact" / "svc" / "beta.py").write_text("def broken(:\n", encoding="utf-8")
    choice, sel = _choose(repo)
    assert choice.everything and choice.python == set(sel.all_python)


# ── web files ────────────────────────────────────────────────────────────────


def test_a_script_chooses_the_browser_tests_that_name_a_word_of_its_changed_lines(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/static/js/widgets/model.js", "widget-size", "widget-size-two")
    choice, _ = _choose(repo)
    assert "tests/e2e/test_widgets.py" in choice.e2e


def test_a_script_loaded_by_a_page_chooses_the_browser_tests_that_name_the_route(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/static/js/widgets/model.js", "size = 3", "size = 4")
    choice, _ = _choose(repo)
    assert (
        "tests/e2e/test_widgets.py" in choice.e2e
    )  # names "/widgets", the page that loads the script
    assert not choice.e2e & set(tool.BROWSER_SMOKE)


def test_a_script_a_page_names_through_the_static_url_helper_chooses_the_browser_tests_of_the_route(
    repo: Path,
) -> None:
    """The templates name their scripts as ``{{ static_url('js/...') }}`` (the URL carries the build of the static files). Neither the
    path nor a word of the changed line is in a browser test: only the page that loads the script leads to one."""
    routes = repo / "openartifact" / "web" / "routes.py"
    routes.write_text(
        routes.read_text(encoding="utf-8")
        + '\n\n@router.get("/gadgets")\ndef gadgets_page():\n    return render("gadgets.html")\n',
        encoding="utf-8",
    )
    _write(
        repo,
        {
            "openartifact/templates/gadgets.html": (
                '{% extends "base.html" %}<script type="module" src="{{ static_url(\'js/zeta/thing.js\') }}"></script>\n'
            ),
            "openartifact/static/js/zeta/thing.js": "export const thing = 1;\n",
            "tests/e2e/test_gadgets_page.py": 'def test_g(page):\n    page.goto("/gadgets")\n',
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "a page that names its script through the helper")
    _edit(repo, "openartifact/static/js/zeta/thing.js", "thing = 1", "thing = 2")
    choice, _ = _choose(repo)
    assert "tests/e2e/test_gadgets_page.py" in choice.e2e
    assert not choice.e2e & set(tool.BROWSER_SMOKE)


def test_a_script_no_browser_test_names_chooses_the_smoke_set_and_says_so(repo: Path) -> None:
    _edit(repo, "openartifact/static/js/other.js", "other = 1", "other = 2")
    choice, _ = _choose(repo)
    assert choice.e2e == set(tool.BROWSER_SMOKE)
    assert any("only the smoke set ran" in line for line in choice.notes)


def test_a_style_chooses_the_browser_test_of_the_same_name(repo: Path) -> None:
    _edit(repo, "openartifact/static/css/miscellaneous.css", "red", "blue")
    choice, _ = _choose(repo)
    assert (
        "tests/e2e/test_miscellaneous.py" in choice.e2e
    )  # `miscellaneous` is in both names, no test names a word of the line


def test_a_template_chooses_the_python_tests_that_ran_its_page_function(repo: Path) -> None:
    data = json.loads((repo / "tests" / "coverage_map.json").read_text())
    data["functions"]["openartifact/web/routes.py"] = {"widgets_page": 0}
    (repo / "tests" / "coverage_map.json").write_text(json.dumps(data), encoding="utf-8")
    _edit(repo, "openartifact/templates/widgets.html", "<script", "<!-- x --><script")
    choice, _ = _choose(repo)
    assert "tests/test_first_things.py" in choice.python  # ran widgets_page in the map
    assert "tests/e2e/test_widgets.py" in choice.e2e


# ── goldens ──────────────────────────────────────────────────────────────────

ASSETS = "tests/test_assets_golden.py"
PERSONAL = "tests/test_acting_person_golden.py"
SHELL = "tests/test_shell_golden.py"
#: The three goldens in small, with what they hash. A path of SAMPLE is in the golden's text and may choose it by name as well, so the
#: tests ask for the reason of the goldens, not only for the choice.
GOLDEN_FILES = {
    ASSETS: (
        'SAMPLE = (\n    "css/base.css",\n    "js/../css/theme.css",\n    "nope.txt",\n    "js",\n'
        '    "../templates/base.html",\n)\n\n\ndef test_golden():\n    assert True\n'
    ),
    PERSONAL: 'PAGE_SHA256 = "0"\n\n\ndef test_page():\n    assert True\n',
    SHELL: 'GOLDEN = "shell_golden.json"\n\n\ndef test_shell():\n    assert True\n',
    "openartifact/i18n/locales/en.json": '{\n "_name": "English",\n "board.title": "Board"\n}\n',
    "openartifact/i18n/locales/de.json": '{\n "_name": "Deutsch",\n "board.title": "Tafel"\n}\n',
    "openartifact/static/css/base.css": "body { margin: 0; }\n",
    "openartifact/static/css/theme.css": "body { color: black; }\n",
    # a region: a page draws it by a name given in Python, no template includes it
    "openartifact/templates/regions/board/menu.html": "<button>menu</button>\n",
}


@pytest.fixture
def goldens(repo: Path) -> Path:
    """The repository with the three goldens, two locale files, the static files the assets golden samples and a region, committed."""
    _write(repo, GOLDEN_FILES)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "goldens")
    return repo


def _golden_reason(choice: Any, path: str) -> str:
    return next((why for p, why, _, _ in choice.reasons if p == path and "by a golden" in why), "")


def test_an_english_locale_file_chooses_the_three_goldens_and_the_run_says_why(
    goldens: Path,
) -> None:
    _edit(goldens, "openartifact/i18n/locales/en.json", '"Board"', '"The board"')
    choice, sel = _choose(goldens)
    assert {ASSETS, PERSONAL, SHELL} <= choice.python
    text = tool.explain(choice, sel, "HEAD", tool.changes_since("HEAD"), True)
    assert f"  openartifact/i18n/locales/en.json: hashed by a golden: {ASSETS} (" in text
    assert f"{PERSONAL} (the English texts of the personal settings page), {SHELL} (" in text
    assert f"{SHELL} (the English texts of the shell of every page) -> 3 Python" in text


@pytest.mark.parametrize(
    "path, text",
    [
        pytest.param(
            "openartifact/i18n/locales/de.json",
            '{\n "_name": "Deutsch",\n "board.title": "Brett"\n}\n',
            id="german",
        ),
        pytest.param(
            "openartifact/i18n/locales/fr.json", '{\n "_name": "Francais"\n}\n', id="new-language"
        ),
    ],
)
def test_another_locale_file_chooses_the_assets_golden_but_not_the_english_personal_page_or_shell(
    goldens: Path, path: str, text: str
) -> None:
    """The personal page and the shell are hashed in English (the page without its dictionary): no other language reaches them."""
    _write(goldens, {path: text})
    choice, _ = _choose(goldens)
    assert ASSETS in choice.python and not choice.python & {PERSONAL, SHELL}
    assert "the dictionary of every language" in _golden_reason(choice, path)


@pytest.mark.parametrize(
    "path, old, new",
    [
        pytest.param(
            "openartifact/templates/widgets.html", "<script", "<p>x</p><script", id="page"
        ),
        pytest.param(
            "openartifact/templates/base.html", "<html>", '<html lang="en">', id="held-by-extends"
        ),
        pytest.param(
            "openartifact/templates/regions/board/menu.html", "menu", "the menu", id="region"
        ),
    ],
)
def test_a_template_chooses_the_three_goldens_also_one_no_include_names(
    goldens: Path, path: str, old: str, new: str
) -> None:
    _edit(goldens, path, old, new)
    choice, _ = _choose(goldens)
    assert {ASSETS, PERSONAL, SHELL} <= choice.python
    assert "every template counts" in _golden_reason(choice, path)


def test_a_deleted_template_chooses_the_three_goldens(goldens: Path) -> None:
    (goldens / "openartifact/templates/regions/board/menu.html").unlink()
    choice, _ = _choose(goldens)
    assert {ASSETS, PERSONAL, SHELL} <= choice.python


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("openartifact/static/css/base.css", id="sampled"),
        pytest.param("openartifact/static/css/theme.css", id="sampled-as-js/../css/theme.css"),
        pytest.param("openartifact/static/nope.txt", id="sampled-as-a-path-that-stays-missing"),
    ],
)
def test_a_static_file_the_assets_golden_samples_chooses_it_but_not_the_personal_page(
    goldens: Path, path: str
) -> None:
    """The pages name a static file under the build of all of them, which the goldens take out: only the sampled bytes count."""
    _write(goldens, {path: "changed { }\n"})
    choice, _ = _choose(goldens)
    assert ASSETS in choice.python and not choice.python & {PERSONAL, SHELL}
    assert f"{ASSETS} (the bytes of a static file of its SAMPLE)" in _golden_reason(choice, path)


@pytest.mark.parametrize(
    "path, old, new",
    [
        pytest.param(
            "openartifact/static/js/widgets/model.js",
            "size = 3",
            "size = 4",
            id="static-not-sampled",
        ),
        pytest.param(
            "openartifact/svc/beta.py",
            "return x - 1",
            "return x - 3",
            id="python-module-of-no-page",
        ),
    ],
)
def test_a_change_that_cannot_touch_what_the_goldens_hash_chooses_neither(
    goldens: Path, path: str, old: str, new: str
) -> None:
    _edit(goldens, path, old, new)
    choice, _ = _choose(goldens)
    assert not choice.python & {ASSETS, PERSONAL, SHELL}
    assert not any("by a golden" in why for _, why, _, _ in choice.reasons)


def test_a_sample_the_tool_cannot_read_makes_every_static_file_choose_the_assets_golden(
    goldens: Path,
) -> None:
    _write(
        goldens,
        {ASSETS: "SAMPLE = tuple(sorted(NAMES))\n\n\ndef test_golden():\n    assert True\n"},
    )
    _git(goldens, "add", "-A")
    _git(goldens, "commit", "-q", "-m", "a sample made by a call")
    _edit(goldens, "openartifact/static/js/other.js", "other = 1", "other = 2")
    choice, _ = _choose(goldens)
    assert ASSETS in choice.python and not choice.python & {PERSONAL, SHELL}
    assert "safety net" in _golden_reason(choice, "openartifact/static/js/other.js")


# ── the report ───────────────────────────────────────────────────────────────


def test_the_explanation_says_what_was_chosen_and_why_and_the_footer_what_was_not_checked(
    repo: Path,
) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    choice, sel = _choose(repo)
    text = tool.explain(choice, sel, "HEAD", tool.changes_since("HEAD"), True)
    assert "Selected: 1 of 7 Python test files" in text
    assert "openartifact/svc/alpha.py: 1 function(s) touched (first)" in text
    footer = tool.footer(choice, sel, True)
    assert "does not replace the full run" in footer
    assert "Not checked:" in footer and "browser tests for a change on the server side" in footer


def test_the_footer_names_mypy_when_it_was_left_out(repo: Path) -> None:
    choice, sel = _choose(repo)
    assert "mypy (--no-types)" in tool.footer(choice, sel, False)


# ── the evaluation on past commits ───────────────────────────────────────────


def test_the_evaluation_finds_the_test_files_a_commit_touched(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _edit(repo, "openartifact/svc/alpha.py", "return x + LIMIT", "return x + LIMIT + 1")
    _edit(repo, "tests/test_first_things.py", "== 4", "== 5")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fix first, with its test")
    assert tool.evaluate([_git(repo, "rev-parse", "HEAD").strip()]) == 0
    out = capsys.readouterr().out
    assert "touched 1/1" in out
    assert "Touched Python test files in the choice: 1 of 1" in out


def test_an_empty_choice_prints_nothing_so_the_shell_cannot_turn_it_into_run_everything(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """pytest without file names runs every test: a blank line from `--select` would be one."""
    _edit(repo, "tests/test_rules.py", "assert True", "assert 1 == 1")
    assert tool.main(["--base", "HEAD", "--select", "e2e"]) == 0
    assert capsys.readouterr().out == ""
    assert tool.main(["--base", "HEAD", "--select", "python"]) == 0
    assert capsys.readouterr().out == "tests/test_rules.py\n"


# ── the audit script ─────────────────────────────────────────────────────────

_AUDIT = Path(__file__).resolve().parents[1] / "tools" / "test_audit.sh"


@pytest.mark.parametrize(
    "args, message",
    [
        (["--changed", "--shard", "1/2"], "--changed is not for --shard"),
        (["--no-types"], "--no-types belongs to --changed"),
    ],
)
def test_the_audit_script_refuses_combinations_that_make_no_sense(
    args: list[str], message: str, tmp_path: Path
) -> None:
    done = subprocess.run(
        ["bash", str(_AUDIT), *args, str(tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert message in done.stderr


# ── the map tool ─────────────────────────────────────────────────────────────


def test_the_lines_that_run_at_import_do_not_make_a_function_run() -> None:
    ranges = mapper.function_ranges(ALPHA)
    # line 1 (a constant), 4, 8 and 15 (def lines), 12 and 13 (class and its body) run when the module is imported
    assert mapper.functions_of_lines(ranges, {1, 4, 8, 12, 13, 15}) == set()
    assert mapper.functions_of_lines(ranges, {5}) == {"first"}
    assert mapper.functions_of_lines(ranges, {16}) == {"Box.open"}


def test_the_innermost_function_gets_the_line() -> None:
    text = "def outer():\n    def inner():\n        return 1\n    return inner\n"
    ranges = mapper.function_ranges(text)
    assert mapper.functions_of_lines(ranges, {3}) == {"outer.inner"}
    assert mapper.functions_of_lines(ranges, {4}) == {"outer"}


def test_a_map_written_and_read_back_gives_the_same_test_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mapper, "MAP", tmp_path / "map.json")
    monkeypatch.setattr(mapper, "ROOT", Path(__file__).resolve().parents[1])
    tests = {
        "tests/test_a.py": {
            "sha1": "a",
            "exit": 0,
            "seconds": 1.0,
            "functions": {"openartifact/x.py": ["f", "g"]},
        },
        "tests/test_b.py": {
            "sha1": "b",
            "exit": 0,
            "seconds": 2.0,
            "functions": {"openartifact/x.py": ["f"]},
        },
    }
    mapper.write(tests, {})
    monkeypatch.setattr(tool, "MAP_FILE", tmp_path / "map.json")
    cmap = tool.CoverageMap.load()
    assert cmap.tests_of_function("openartifact/x.py", "f") == {
        "tests/test_a.py",
        "tests/test_b.py",
    }
    assert cmap.tests_of_function("openartifact/x.py", "g") == {"tests/test_a.py"}
    assert cmap.tests_of_function("openartifact/x.py", "h") is None
    assert cmap.tests_of_file("openartifact/x.py") == {"tests/test_a.py", "tests/test_b.py"}


# ── the real repository ──────────────────────────────────────────────────────

_REAL = Path(__file__).resolve().parents[1]


def test_the_central_files_the_net_names_exist_so_a_rename_cannot_void_it() -> None:
    missing = [p for p in tool.CENTRAL if not (_REAL / p).exists()]
    assert missing == [], f"renamed or removed: {missing}; update CENTRAL in tools/test_changed.py"
    for pattern in [*tool.CENTRAL_PATTERNS, *tool.WIDE_PATTERNS]:
        assert list(
            _REAL.glob(pattern.replace("/*", "/**/*") if pattern.endswith("/*") else pattern)
        ), pattern


def test_the_browser_smoke_files_exist() -> None:
    assert [p for p in tool.BROWSER_SMOKE if not (_REAL / p).is_file()] == []


def test_the_goldens_the_net_names_exist_and_their_sample_is_read() -> None:
    """A renamed golden, locale directory or ``SAMPLE`` would void the rule without a word: it fails here instead."""
    assert [g for g in tool.GOLDENS if not (_REAL / g).is_file()] == []
    for pattern in {p for hashed in tool.GOLDENS.values() for p in hashed}:
        assert list(_REAL.glob(pattern.replace("/*", "/**/*"))), pattern
    sampled = tool.sampled_static((_REAL / tool.STATIC_SAMPLE).read_text(encoding="utf-8"))
    assert sampled is not None, f"the SAMPLE of {tool.STATIC_SAMPLE} is no longer read"
    assert "openartifact/static/css/base.css" in sampled
    assert all(p.startswith("openartifact/") for p in sampled)


def test_the_committed_map_is_well_formed() -> None:
    path = _REAL / "tests" / "coverage_map.json"
    if not path.exists():
        pytest.skip("no map committed yet (tools/test_map.py --build)")
    data = json.loads(path.read_text(encoding="utf-8"))
    n_tests, n_sets = len(data["tests"]), len(data["sets"])
    assert all(0 <= i < n_tests for s in data["sets"] for i in s)
    assert all(0 <= n < n_sets for fns in data["functions"].values() for n in fns.values())
