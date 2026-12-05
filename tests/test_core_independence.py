"""The core imports nothing of a distribution and knows no name of one (ADR-131); a distribution is found through the
entry-point group, and the application announces itself there."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from openartifact.distribution import DISTRIBUTION, ENTRY_POINT_GROUP, build_core
from openartifact_core import Distribution, discover

ROOT = Path(__file__).parent.parent
CORE = ROOT / "openartifact_core"
#: The names of distributions and of what only a distribution has; none may appear in the core.
NAMES = ("openartifact", "assistant")
#: Words of the application (distribution 0) that the core must not use, in identifiers, comments or text: the core knows slots,
#: contributions, regions and chains, not what a distribution puts into them. A word is a whole word in any case, with an
#: optional plural; ``snake_case`` and ``camelCase`` names are split into words first. Words of the core itself (``task`` of
#: ``BackgroundTask``, ``step``, ``route``, ``chain``) are not on the list.
APPLICATION_WORDS = (
    "card",
    "board",
    "pipeline",
    "lane",
    "artifact",
    "agent",
    "assistant",
    "execution",
    "node",
    "guard",
    "handbook",
    "workflow",
    "mcp",
)
#: An explicit, reasoned exception: file name -> words that file may use. None is needed today; add one only with a reason.
WORD_EXCEPTIONS: dict[str, tuple[str, ...]] = {
    # the core hosts an MCP server with no function of its own (ADR-131, addendum 28): the protocol is the core's word, what the tools do is not
    "mcp.py": ("mcp",),
    "registry.py": ("mcp",),  # declares the slots of mcp.py
    "__init__.py": ("mcp",),  # exports them
}


def imports_of(source: str) -> list[str]:
    """Every module an ``import`` or ``from ... import`` statement of ``source`` names (relative imports are the core's own)."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append(node.module)
    return found


def foreign(modules: list[str]) -> list[str]:
    return [m for m in modules if m == "openartifact" or m.startswith("openartifact.")]


def names_in(text: str, names: tuple[str, ...]) -> list[str]:
    """The ``names`` the text contains, in any case; the package's own name ``openartifact_core`` is not one."""
    lowered = text.lower().replace("openartifact_core", "")
    return [n for n in names if n.lower() in lowered]


def words_of(text: str) -> set[str]:
    """The lower-case words of a text; ``snake_case`` and ``camelCase`` are split, a trailing plural ``s`` is cut."""
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return {
        w[:-1] if w.endswith("s") and len(w) > 3 else w
        for w in (x.lower() for x in re.findall(r"[A-Za-z]+", split))
    }


def application_words_in(text: str, allowed: tuple[str, ...] = ()) -> list[str]:
    """The application words the text uses, except the ``allowed`` ones."""
    found = words_of(text)
    return [w for w in APPLICATION_WORDS if w in found and w not in allowed]


def installed_names() -> tuple[str, ...]:
    return tuple(ep.name for ep in metadata.entry_points(group=ENTRY_POINT_GROUP))


def core_files() -> list[Path]:
    files = sorted(CORE.rglob("*.py"))
    assert files, "no file found: the test looks at the wrong folder"
    return files


# ── the walk itself is checked first ─────────────────────────────────


def test_the_walk_sees_every_form_of_an_import() -> None:
    source = (
        "import os\nimport openartifact\nimport openartifact.web.routes as r\n"
        "from openartifact import app\nfrom openartifact.api import x\nfrom . import sibling\n"
        "from openartifact_core import y\nfrom __future__ import annotations\n"
    )
    assert foreign(imports_of(source)) == [
        "openartifact",
        "openartifact.web.routes",
        "openartifact",
        "openartifact.api",
    ]


def test_the_name_scan_sees_a_name_in_any_case_but_not_the_core_package() -> None:
    assert names_in("# the OpenArtifact app", NAMES) == ["openartifact"]
    assert names_in("an Assistant panel", NAMES) == ["assistant"]
    assert names_in("from openartifact_core import x", NAMES) == []


def test_the_word_scan_sees_application_concepts_in_every_spelling() -> None:
    # negative cases: each of these must be caught, or the scan would let a card slip into the core unseen
    assert application_words_in("def move_card(card_id): ...") == ["card"]
    assert application_words_in("class PipelineRunner: ...") == ["pipeline"]
    assert application_words_in("# the Lanes of a board") == ["board", "lane"]
    assert application_words_in("nodeKind = 1  # an agent step") == ["agent", "node"]
    assert application_words_in("the executions page") == ["execution"]
    # positive cases: the vocabulary of the core stays free
    assert (
        application_words_in("class BackgroundTask: a slot, a region, a chain, a step, a route")
        == []
    )
    assert application_words_in("a cardinal rule; a boardwalk; the lanes", allowed=("lane",)) == []
    # an exception is explicit and per file
    assert application_words_in("a card", allowed=("card",)) == []


# ── the core ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("path", core_files(), ids=lambda p: p.name)
def test_a_file_of_the_core_imports_no_distribution(path: Path) -> None:
    assert foreign(imports_of(path.read_text())) == []


@pytest.mark.parametrize("path", core_files(), ids=lambda p: p.name)
def test_a_file_of_the_core_names_no_distribution(path: Path) -> None:
    assert names_in(path.read_text(), (*NAMES, *installed_names())) == []


@pytest.mark.parametrize("path", core_files(), ids=lambda p: p.name)
def test_a_file_of_the_core_uses_no_application_concept(path: Path) -> None:
    allowed = WORD_EXCEPTIONS.get(path.name, ())
    assert application_words_in(path.read_text(), allowed) == []


def test_a_core_file_that_uses_an_application_word_is_caught(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        '"""Moves a card to the next lane."""\n\n\ndef next_lane(card: int) -> int:\n    return card + 1\n'
    )
    assert application_words_in(bad.read_text()) == ["card", "lane"]
    assert application_words_in(bad.read_text(), WORD_EXCEPTIONS.get(bad.name, ())) == [
        "card",
        "lane",
    ]


def test_the_core_runs_alone_without_loading_any_distribution() -> None:
    code = (
        "import sys\n"
        "import openartifact_core\n"
        "from openartifact_core import load, new_registry\n"
        "r = new_registry(); load(r, [])\n"
        "assert r.describe()['distributions'] == []\n"
        "bad = [m for m in sys.modules if m == 'openartifact' or m.startswith('openartifact.')]\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# ── the wheel and the announcement ───────────────────────────────────


def test_the_wheel_carries_the_core_and_the_application_announces_its_distribution() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert config["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "openartifact",
        "openartifact_core",
    ]
    points = config["project"]["entry-points"][ENTRY_POINT_GROUP]
    assert points == {"openartifact": "openartifact.distribution:DISTRIBUTION"}
    assert isinstance(DISTRIBUTION, Distribution)


class FakePoint:
    def __init__(self, name: str, loaded: Any, fail: bool = False) -> None:
        self.name, self._loaded, self._fail = name, loaded, fail

    def load(self) -> Any:
        if self._fail:
            raise ImportError("gone")
        return self._loaded


def patch_points(monkeypatch: pytest.MonkeyPatch, points: list[FakePoint]) -> None:
    def entry_points(*, group: str) -> list[FakePoint]:
        assert group == "some.group"
        return points

    monkeypatch.setattr("openartifact_core.loader.metadata.entry_points", entry_points)


def test_discovery_loads_an_object_or_a_function_and_skips_what_is_not_a_distribution(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    one = Distribution("one", "1", lambda ctx: None)
    two = Distribution("two", "1", lambda ctx: None)
    patch_points(
        monkeypatch,
        [
            FakePoint("one", one),
            FakePoint("two", lambda: two),
            FakePoint("broken", None, fail=True),
            FakePoint("wrong", "text"),
        ],
    )
    with caplog.at_level("WARNING", logger="openartifact_core"):
        found = discover("some.group")
    assert [d.name for d in found] == ["one", "two"]
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "'broken' could not be loaded" in messages
    assert "'wrong' of 'some.group' is no distribution" in messages


def test_a_discovered_distribution_is_loaded_with_the_application(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extra = Distribution("extra", "0.1", lambda ctx: None, needs=("openartifact",))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [extra, DISTRIBUTION])
    registry = build_core(discovery=True)
    assert [d.name for d in registry.loaded] == [
        "openartifact",
        "extra",
    ]  # itself once, the other after its need
    assert registry.refused == []


def test_the_application_alone_loads_without_discovery() -> None:
    registry = build_core()
    assert [d.name for d in registry.loaded] == ["openartifact"]
    assert registry.refused == []
