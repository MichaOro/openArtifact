"""The public surface of distribution 0 for other distributions: the module ``openartifact.extension``.

A name of ``openartifact`` is public only if it is in ``openartifact.extension.__all__``; everything else under ``openartifact.*`` is
internal. The facade only re-exports (the same objects as the internal modules), the example distribution imports nothing of
``openartifact`` but the facade and nothing of the core but the names of ``openartifact_core.__all__``, and the example states the
versions of the application and of the core it works with.
"""

from __future__ import annotations

import ast
import importlib
import json
import re
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

import openartifact_core
from openartifact import version
from openartifact_core import CORE_API_VERSION, Distribution, accepts_core

FACADE = "openartifact.extension"
EXAMPLE = Path(__file__).parent.parent / "examples" / "notes-distribution"
EXAMPLE_PACKAGE = EXAMPLE / "openartifact_notes_example"
FACADE_SOURCE = Path(__file__).parent.parent / "openartifact" / "extension.py"

#: Each public name of the facade and the internal module and name it is taken from: the facade must hand out the same object.
ORIGINS = {
    "NAV_SLOT": ("openartifact.navmodel", "NAV_SLOT"),
    "NavLinkEntry": ("openartifact.navmodel", "NavLinkEntry"),
    "AGENT_TOOLS_SLOT": ("openartifact.agents.tool_slot", "SLOT"),
    "ToolEnv": ("openartifact.agents.tool_slot", "ToolEnv"),
    "ToolFunction": ("openartifact.agents.tool_slot", "ToolFunction"),
    "ToolSpec": ("openartifact.agents.tool_slot", "ToolSpec"),
    "FINDINGS_SLOT": ("openartifact.ui.regions.system", "FINDINGS_SLOT"),
    "CheckContext": ("openartifact.startup_findings", "CheckContext"),
    "Finding": ("openartifact.startup_findings", "Finding"),
    "HANDBOOK_SLOT": ("openartifact.handbook.documents", "SLOT"),
    "SHELL_MODULES_SLOT": ("openartifact.ui.regions.shell", "MODULES_SLOT"),
    "SETTINGS_TABS_SLOT": ("openartifact.ui.regions.settings", "TABS_SLOT"),
    "SETTINGS_SECTIONS_SLOT": ("openartifact.ui.regions.settings", "SECTIONS_SLOT"),
    "PROVIDERS_SECTIONS_SLOT": ("openartifact.ui.regions.providers", "SECTIONS_SLOT"),
    "PROVIDERS_ROW_ACTIONS_SLOT": ("openartifact.ui.regions.providers", "ROW_ACTIONS_SLOT"),
    "CREDENTIALS_SECTIONS_SLOT": ("openartifact.ui.regions.credentials", "SECTIONS_SLOT"),
    "EXECUTIONS_SUMMARY_SLOT": ("openartifact.ui.regions.executions", "SUMMARY_SLOT"),
    "EXECUTIONS_FILTERS_SLOT": ("openartifact.ui.regions.executions", "FILTERS_SLOT"),
    "EXECUTIONS_COLUMNS_SLOT": ("openartifact.ui.regions.executions", "COLUMNS_SLOT"),
    "EXECUTIONS_ROW_ACTIONS_SLOT": ("openartifact.ui.regions.executions", "ROW_ACTIONS_SLOT"),
    "EXECUTION_FLOW_PANELS_SLOT": ("openartifact.ui.regions.executions", "PANELS_SLOT"),
    "EDITOR_TOOLBAR_SLOT": ("openartifact.ui.regions.editor", "TOOLBAR_SLOT"),
    "EDITOR_INSPECTOR_PANELS_SLOT": ("openartifact.ui.regions.editor", "INSPECTOR_PANELS_SLOT"),
    "LISTS_COLUMNS_SLOT": ("openartifact.ui.regions.lists", "COLUMNS_SLOT"),
    "BOARD_CARD_PARTS_SLOT": ("openartifact.ui.regions.board", "CARD_PARTS_SLOT"),
    "BOARD_MENU_SLOT": ("openartifact.ui.regions.board", "MENU_SLOT"),
    "ARTIFACT_DIALOG_TABS_SLOT": ("openartifact.ui.regions.artifact_dialog", "DIALOG_TABS_SLOT"),
    "ARTIFACT_FIELD_TYPES_SLOT": ("openartifact.ui.regions.artifact_dialog", "FIELD_TYPES_SLOT"),
}

#: The release configuration: it names the files the release of the application writes its version into.
RELEASE_CONFIG = Path(__file__).parent.parent / "release-please-config.json"
#: The mark on a line whose version number the release replaces (release-please, the generic updater).
RELEASE_MARK = "x-release-please-version"


def example_requirements() -> list[str]:
    """What the example requires of the application, as its ``pyproject.toml`` says it: the one place that holds the number."""
    project = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return [d for d in project["dependencies"] if d.startswith("openartifact")]


#: What the example states it works with: the core (``Distribution(core=...)``). The application's version is in its package requirement.
CORE_REQUIREMENT = ">=1.1,<2"


def _facade_names() -> list[str]:
    module = importlib.import_module(FACADE)
    return list(module.__all__)


def private_imports(source: str, facade_names: list[str]) -> list[str]:
    """The imports of ``source`` a foreign distribution must not use: any module of ``openartifact`` but the facade, a name the facade
    does not offer, a module of the core below ``openartifact_core`` or a name of the core outside ``openartifact_core.__all__``."""
    core_names = set(openartifact_core.__all__)
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name == "openartifact" or (name.startswith("openartifact.") and name != FACADE):
                    found.append(f"line {node.lineno}: import {name} (internal to distribution 0)")
                elif name.startswith("openartifact_core."):
                    found.append(f"line {node.lineno}: import {name} (a module inside the core)")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            module = node.module
            names = [alias.name for alias in node.names]
            if module == FACADE:
                found += [
                    f"line {node.lineno}: from {module} import {n} (not offered by the facade)"
                    for n in names
                    if n not in facade_names
                ]
            elif module == "openartifact":
                found += [
                    f"line {node.lineno}: from openartifact import {n} (internal to distribution 0)"
                    for n in names
                    if n != "extension"
                ]
            elif module.startswith("openartifact."):
                found.append(
                    f"line {node.lineno}: from {module} import ... (internal to distribution 0)"
                )
            elif module.startswith("openartifact_core."):
                found.append(
                    f"line {node.lineno}: from {module} import ... (a module inside the core)"
                )
            elif module == "openartifact_core":
                found += [
                    f"line {node.lineno}: from openartifact_core import {n} (not a public name of the core)"
                    for n in names
                    if n not in core_names
                ]
    return found


def _example_sources() -> list[Path]:
    return sorted(p for p in EXAMPLE_PACKAGE.rglob("*.py") if "__pycache__" not in p.parts)


# ── the facade ──────────────────────────────────────────────────────────


def test_every_public_name_of_the_facade_resolves() -> None:
    module = importlib.import_module(FACADE)
    missing = [name for name in module.__all__ if not hasattr(module, name)]
    assert not missing, f"names in {FACADE}.__all__ that the module does not have: {missing}"
    assert len(module.__all__) == len(set(module.__all__)), "a name is listed twice in __all__"


def test_the_facade_hands_out_the_same_objects_as_the_internal_modules() -> None:
    module = importlib.import_module(FACADE)
    assert sorted(module.__all__) == sorted(ORIGINS), (
        "the public names of the facade changed; name the internal origin of a new name in ORIGINS (or drop the stale entry)"
    )
    for name, (origin, attribute) in ORIGINS.items():
        assert getattr(module, name) is getattr(importlib.import_module(origin), attribute), (
            f"{FACADE}.{name} is not {origin}.{attribute}"
        )


def test_the_facade_only_re_exports() -> None:
    """No function, class or value of its own: the module is a docstring, imports and ``__all__``."""
    tree = ast.parse(FACADE_SOURCE.read_text(encoding="utf-8"))
    own = [
        f"line {node.lineno}: {type(node).__name__}"
        for node in tree.body
        if not isinstance(node, ast.Import | ast.ImportFrom)
        and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
        and not (
            isinstance(node, ast.Assign)
            and [t.id for t in node.targets if isinstance(t, ast.Name)] == ["__all__"]
        )
    ]
    assert not own, f"{FACADE} defines something of its own: {own}"
    docstring = ast.get_docstring(tree) or ""
    assert "is internal and may change" in docstring


#: Run in a fresh interpreter: counts the registries built while the facade is imported and lists the modules it loaded.
IMPORT_PROBE = """
import json, sys
import openartifact_core.registry as registry
built = []
original = registry.Registry.__init__
def counting(self, *args, **kwargs):
    built.append(1)
    original(self, *args, **kwargs)
registry.Registry.__init__ = counting
import openartifact.extension
sys.stderr.write(json.dumps({"built": len(built), "modules": sorted(sys.modules)}))
"""


def test_importing_the_facade_builds_nothing_prints_nothing_and_loads_no_composition() -> None:
    done = subprocess.run(
        [sys.executable, "-c", IMPORT_PROBE],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "", "importing the facade printed something"
    report = json.loads(done.stderr)
    assert report["built"] == 0, "importing the facade built a core registry"
    heavy = [
        m
        for m in report["modules"]
        if m in ("openartifact.app", "openartifact.distribution")
        or m.startswith(("openartifact.api", "openartifact.web"))
    ]
    assert heavy == [], f"importing the facade loaded the composition or the HTTP layers: {heavy}"
    assert "openartifact.extension" in report["modules"]


# ── the example uses only the facade and the public names of the core ──


def test_the_example_has_python_modules_to_check() -> None:
    assert len(_example_sources()) >= 7


@pytest.mark.parametrize("path", _example_sources(), ids=lambda p: p.name)
def test_the_example_imports_only_the_facade_and_the_public_core(path: Path) -> None:
    found = private_imports(path.read_text(encoding="utf-8"), _facade_names())
    assert not found, f"{path.relative_to(EXAMPLE)} imports internals:\n    " + "\n    ".join(found)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "from openartifact.navmodel import NavLinkEntry\n",
            r"from openartifact\.navmodel import .*internal",
        ),
        (
            "import openartifact.agents.tool_slot\n",
            r"import openartifact\.agents\.tool_slot \(internal",
        ),
        ("from openartifact import i18n\n", r"from openartifact import i18n \(internal"),
        ("import openartifact\n", r"import openartifact \(internal"),
        (
            "from openartifact_core.routers import ROUTERS_SLOT\n",
            r"openartifact_core\.routers .*inside the core",
        ),
        (
            "import openartifact_core.registry\n",
            r"import openartifact_core\.registry \(a module inside the core",
        ),
        (
            "from openartifact_core import _parse\n",
            r"import _parse \(not a public name of the core",
        ),
        (
            "from openartifact.extension import Settings\n",
            r"import Settings \(not offered by the facade",
        ),
        (
            "def register(ctx):\n    from openartifact.ui.regions.board import MENU_SLOT\n",
            r"line 2: from openartifact\.ui\.regions\.board",
        ),
        (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from openartifact.config import Settings\n",
            r"line 3: from openartifact\.config",
        ),
    ],
)
def test_an_internal_import_is_caught(source: str, expected: str) -> None:
    found = private_imports(source, _facade_names())
    assert len(found) == 1, found
    assert re.search(expected, found[0]), found[0]


def test_the_facade_and_the_public_core_are_allowed() -> None:
    source = (
        "from openartifact.extension import NAV_SLOT, NavLinkEntry\n"
        "from openartifact import extension\n"
        "import openartifact.extension\n"
        "from openartifact_core import Distribution, ROUTERS_SLOT\n"
        "import openartifact_core\n"
        "from . import board\n"
        "from openartifact_notes_example import lists\n"
    )
    assert private_imports(source, _facade_names()) == []


# ── versions: the example states what it works with ─────────────────────


def test_the_example_pins_one_minor_version_of_the_application() -> None:
    """Before 1.0 a minor version may break the surface. ``~=X.Y.Z`` with three parts accepts ``X.Y.Z`` and every later patch version of
    ``X.Y``, and no other minor version (``~=X.Y`` with two parts would accept the whole major version)."""
    (requirement,) = example_requirements()
    found = re.fullmatch(r"openartifact~=(\d+)\.(\d+)\.(\d+)", requirement)
    assert found is not None, f"the example requires {requirement!r}, not openartifact~=X.Y.Z"
    assert int(found.group(1)) == 0


def range_fits_application(window: str, application: str) -> bool:
    """Whether the range ``window`` (``~=X.Y.Z``) names the minor version of ``application`` or the one directly after it: the
    running version, or the next release, which is the one the surface ships with."""
    major, minor = (int(n) for n in window.removeprefix("~=").split(".")[:2])
    app_major, app_minor = (int(n) for n in application.split(".")[:2])
    return major == app_major and minor in (app_minor, app_minor + 1)


@pytest.mark.parametrize(
    ("window", "application", "fits"),
    [
        ("~=0.3.0", "0.3.2", True),  # the running minor version
        ("~=0.3.0", "0.2.0", True),  # the one directly after it
        ("~=0.4.0", "0.2.0", False),  # two minor versions away: stale
        ("~=0.2.0", "0.4.1", False),  # behind the application
        ("~=1.3.0", "0.2.0", False),  # another major version
    ],
)
def test_a_range_fits_the_application_only_at_its_minor_version_or_the_next(
    window: str, application: str, fits: bool
) -> None:
    assert range_fits_application(window, application) is fits


def test_the_range_of_the_example_follows_the_version_of_the_application() -> None:
    """The range cannot go stale silently: when the application moves on by a minor version, this fails until the example moves too.
    The release moves it (see the next two tests), so this fails only when that is broken or the version was changed by hand."""
    (requirement,) = example_requirements()
    window = requirement.removeprefix("openartifact")
    assert range_fits_application(window, version.__version__), (
        f"the example pins openartifact{window}, but the application is {version.__version__}: the release writes the version into "
        "examples/notes-distribution/pyproject.toml (release-please-config.json); pin its minor version (or the next one) there"
    )


def test_the_release_writes_the_version_into_the_requirement_of_the_example() -> None:
    """The release replaces the version number on every marked line of the files its configuration names with the generic updater. The
    example's ``pyproject.toml`` is one of them, and the mark is on the line of the requirement and on no other line."""
    files = json.loads(RELEASE_CONFIG.read_text(encoding="utf-8"))["packages"]["."]["extra-files"]
    assert {"type": "generic", "path": "examples/notes-distribution/pyproject.toml"} in files
    lines = (EXAMPLE / "pyproject.toml").read_text(encoding="utf-8").splitlines()
    marked = [line for line in lines if RELEASE_MARK in line]
    assert len(marked) == 1, marked
    assert re.fullmatch(rf'\s*"openartifact~=\d+\.\d+\.\d+",\s*# {RELEASE_MARK}', marked[0]), (
        marked[0]
    )


def test_the_file_is_still_read_as_toml_after_the_release_wrote_a_version() -> None:
    """What the generic updater does to a marked line: the first ``X.Y.Z`` on it becomes the new version. After that the file states the
    new version as the example's requirement and nothing else changed."""
    text = (EXAMPLE / "pyproject.toml").read_text(encoding="utf-8")
    written = "\n".join(
        re.sub(r"\d+\.\d+\.\d+", "9.8.7", line, count=1) if RELEASE_MARK in line else line
        for line in text.splitlines()
    )
    before, after = tomllib.loads(text)["project"], tomllib.loads(written)["project"]
    assert [d for d in after["dependencies"] if d.startswith("openartifact")] == [
        "openartifact~=9.8.7"
    ]
    assert {k: v for k, v in after.items() if k != "dependencies"} == {
        k: v for k, v in before.items() if k != "dependencies"
    }
    assert range_fits_application("~=9.8.7", "9.8.7")


def test_the_example_states_the_range_of_the_core_and_it_accepts_this_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    sys.modules.pop("openartifact_notes_example", None)
    try:
        distribution = importlib.import_module("openartifact_notes_example").distribution
    finally:
        for name in [n for n in sys.modules if n.startswith("openartifact_notes_example")]:
            sys.modules.pop(name)
    assert isinstance(distribution, Distribution)
    assert distribution.core == CORE_REQUIREMENT
    assert accepts_core(distribution.core, CORE_API_VERSION)
    source = (EXAMPLE_PACKAGE / "__init__.py").read_text(encoding="utf-8")
    assert f'core="{CORE_REQUIREMENT}"' in source, (
        "the range is written in the call, not left to the default"
    )


# ── the guide's examples follow the same rule ────────────────────────────

GUIDE = Path(__file__).parent.parent / "docs" / "guides" / "extending.md"
#: Import lines of the guide that show a change inside distribution 0 itself, not code of another distribution, with the reason.
INSIDE_DISTRIBUTION_0 = {
    "from openartifact.ui import forms": "a custom widget of a form manifest is registered inside distribution 0 (its form registry)",
}


def guide_snippets(text: str) -> list[tuple[int, str]]:
    """The Python code blocks of the guide that import something: the line of the fence and the block, dedented."""
    snippets: list[tuple[int, str]] = []
    block: list[str] | None = None
    start = 0
    for number, line in enumerate(text.splitlines(), 1):
        fence = line.strip()
        if block is None and fence.startswith("```python"):
            block, start = [], number
        elif block is not None and fence == "```":
            source = textwrap.dedent("\n".join(block))
            if re.search(r"^\s*(from|import)\s", source, re.MULTILINE):
                snippets.append((start, source))
            block = None
        elif block is not None:
            block.append(line)
    return snippets


def test_the_guide_has_examples_with_imports_and_one_uses_the_facade() -> None:
    snippets = guide_snippets(GUIDE.read_text(encoding="utf-8"))
    assert len(snippets) >= 6, [line for line, _ in snippets]
    assert any(f"from {FACADE} import" in source for _, source in snippets)


@pytest.mark.parametrize(
    ("line", "source"),
    [
        pytest.param(line, source, id=f"line-{line}")
        for line, source in guide_snippets(GUIDE.read_text(encoding="utf-8"))
    ],
)
def test_an_example_of_the_guide_imports_only_the_facade_and_the_public_core(
    line: int, source: str
) -> None:
    kept = "\n".join(
        text if text.strip() not in INSIDE_DISTRIBUTION_0 else "" for text in source.splitlines()
    )
    found = private_imports(kept, _facade_names())
    assert not found, (
        f"docs/guides/extending.md, the block at line {line}, imports internals:\n    "
        + "\n    ".join(found)
    )


def test_the_snippet_reader_finds_indented_blocks_and_skips_other_languages() -> None:
    text = (
        "```python\nx = 1\n```\n"
        "   ```python\n   from openartifact.navmodel import NAV_SLOT\n   ```\n"
        "```js\nimport x from 'y';\n```\n"
    )
    (only,) = guide_snippets(text)
    assert only == (4, "from openartifact.navmodel import NAV_SLOT")
    assert private_imports(only[1], _facade_names()) == [
        "line 1: from openartifact.navmodel import ... (internal to distribution 0)"
    ]


#: The documents that show the example's ranges to a reader.
DOCUMENTS = (GUIDE, EXAMPLE / "README.md")


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda p: p.name)
def test_the_guide_and_the_readme_write_the_ranges_the_example_states(document: Path) -> None:
    text = document.read_text(encoding="utf-8")
    cores = re.findall(r'core="([^"]*)"', text)
    assert cores, f"{document.name} shows no range of the core"
    assert set(cores) == {CORE_REQUIREMENT}, f"{document.name} writes core={sorted(set(cores))}"
    # the number of the application's version is in the example's pyproject.toml only (the release writes it there): a document shows the
    # form and names no version, so it cannot go stale with a release
    assert "`openartifact~=X.Y.Z`" in text, (
        f"{document.name} does not show the form of the requirement"
    )
    numbered = re.findall(r"openartifact\s*(?:~=|==|>=|<=|>|<)\s*[0-9][0-9.]*", text)
    assert numbered == [], f"{document.name} names a version of the application: {numbered}"
