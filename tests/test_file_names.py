"""Time formats of ``${now}`` in references and the safe name of a Workbench file (card #448 follow-up): the forms of references side by side
in one text, the replacement of characters, the limit of 100 and the note of the step."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from openartifact.engine import clock
from openartifact.engine.context import (
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    parse,
    references_in,
)
from openartifact.engine.file_names import MAX_NAME_CHARS, SafeName
from openartifact.engine.workbench import Saved, check_name
from openartifact.engine.workbench_runner import run_workbench


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    moment = datetime(2026, 12, 15, 9, 5, 7, 12345, tzinfo=UTC)
    monkeypatch.setattr(clock, "utcnow", lambda: moment)


def _view() -> RunView:
    context = RunContext({"vars": {}, "card": {"title": "Fix: a/b"}, "inputs": {"x": "in-put"}})
    listed: list[dict[str, str]] = []
    for name, output, data in (
        ("Agent", "review text", {}),
        ("Code", "", {"x": "42"}),
    ):
        listed.append({"id": name, "name": name, "kind": "http"})
        context.nodes[name] = {"output": output, "data": data}
    return RunView(context, NodeIndex.of_graphs([{"name": "Act", "nodes": listed}]))


# ── references side by side ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("${(Agent).output}${(Code).data.x}", "review text42"),
        ("${now:date}_${card.title}.md", "2026-12-15_Fix: a/b.md"),
        ("${input.x}${now:%Y%m%d}", "in-put20261215"),
        ("${now}", "2026-12-15T09:05:07Z"),
        ("a ${now:%H:%M} b ${now:%L} c ${(Agent).output}", "a 09:05 b 012 c review text"),
        ("${now:%Y}-${now:date}", "2026-2026-12-15"),
    ],
)
def test_references_side_by_side_in_one_text(text: str, shown: str) -> None:
    assert _view().render(text) == shown


def test_the_colon_of_a_now_format_does_not_confuse_other_references() -> None:
    found = references_in("${now:%H:%M:%S} ${(Agent).output} ${now:date}")
    assert [(f[1].kind if f[1] else None) for f in found] == ["now", "node", "now"]
    assert [f[2] for f in found] == ["", "", ""]


def test_an_unknown_code_is_malformed_when_parsed_and_fails_a_render() -> None:
    with pytest.raises(
        ContextError, match=r"malformed reference \$\{now:%Y%h\}.*holds %h.*allowed: %Y, %m"
    ):
        parse("now:%Y%h")
    with pytest.raises(ContextError, match="holds %h"):
        _view().render("x ${now:%Y%h}")


def test_now_with_a_path_stays_malformed() -> None:
    with pytest.raises(ContextError, match="malformed reference"):
        parse("now.year")


# ── the safe name ─────────────────────────────────────────────────────


def _name(template: str, view: RunView | None = None) -> tuple[str, SafeName]:
    safe = SafeName()
    rendered = (view or _view()).render(template, value_filter=safe.value).strip()
    return safe.finish(rendered, template), safe


def test_the_default_now_makes_a_name_the_rules_accept() -> None:
    name, safe = _name("code_review_${now}.md")
    assert name == "code_review_2026-12-15T09_05_07Z.md"
    assert check_name(name) == name
    assert safe.replaced == 2
    assert safe.notes == [
        "2 characters of the file name replaced by _ (only letters, digits, . _ - and space are allowed)"
    ]


def test_a_slash_of_a_value_makes_no_folder_and_no_dotdot() -> None:
    name, _ = _name("${card.title}.md")
    assert name == "Fix_ a_b.md"
    view = _view()
    view.context.card["title"] = "../../etc/x"
    name, safe = _name("${card.title}", view)
    assert name == ".._.._etc_x"
    assert "/" not in name
    assert safe.replaced == 3


def test_a_slash_the_owner_typed_stays_a_folder_mark() -> None:
    name, safe = _name("reports/${now:date}/${card.title}.md")
    assert name == "reports/2026-12-15/Fix_ a_b.md"
    assert safe.replaced == 2  # the colon and the slash of the title; none of the typed ones


def test_a_character_the_template_itself_holds_is_replaced_too() -> None:
    name, safe = _name("a:b*c.md")
    assert name == "a_b_c.md"
    assert safe.replaced == 2


def test_a_name_that_needs_no_change_has_no_note() -> None:
    name, safe = _name("${now:date}_${input.x}.md")
    assert name == "2026-12-15_in-put.md"
    assert safe.notes == []


def test_a_long_name_is_cut_to_100_and_keeps_its_ending() -> None:
    view = _view()
    view.context.card["title"] = "x" * 300
    name, safe = _name("${card.title}.md", view)
    assert MAX_NAME_CHARS == 100
    assert len(name) == 100 and name.endswith("x.md") and name.startswith("xxx")
    assert name == "x" * 97 + ".md"
    assert safe.notes == ["the file name was shortened to 100 characters"]
    assert "x" * 20 not in " ".join(safe.notes), "the note never holds the value"


def test_a_long_name_without_an_ending_is_cut_and_does_not_end_with_a_dot() -> None:
    view = _view()
    view.context.card["title"] = "y" * 99 + ". tail"
    name, _ = _name("${card.title}", view)
    assert name == "y" * 99
    assert check_name(name) == name


def test_only_the_last_part_is_cut() -> None:
    view = _view()
    view.context.card["title"] = "z" * 150
    name, _ = _name("docs/${card.title}.txt", view)
    folder, _, last = name.partition("/")
    assert folder == "docs" and len(last) == 100 and last.endswith(".txt")


def test_the_strict_rules_of_a_path_still_apply_to_the_result() -> None:
    for template, why in (
        ("../x.md", r"empty, '\.' or '\.\.' part"),
        ("/etc/x", "is absolute"),
        ("a//b", r"empty, '\.' or '\.\.' part"),
    ):
        name, _ = _name(template)
        with pytest.raises(Exception, match=why):
            check_name(name)
    with pytest.raises(Exception, match="needs a path that is text"):
        check_name(_name("${input.none}", _empty_value_view())[0])


def _empty_value_view() -> RunView:
    view = _view()
    view.context.inputs["none"] = ""
    return view


# ── the Workbench node ────────────────────────────────────────────────


class _Bench:
    def __init__(self) -> None:
        self.added: list[dict[str, Any]] = []
        self.taken: set[str] = set()
        self.there: list[str] = []

    async def listing(self, task_id: str) -> list[Any]:
        return [SimpleNamespace(path=path) for path in self.there]

    async def add(self, **kwargs: Any) -> Saved:
        path = check_name(kwargs["path"])
        self.added.append(kwargs)
        renamed = path in self.taken
        return Saved(path + "-1" if renamed else path, path, len(kwargs["text"]), renamed, False)


def _node_view() -> RunView:
    base = _view()
    return replace(base, task_id="t1", execution_id="e1")


async def test_the_workbench_node_keeps_the_owners_failing_name_safely() -> None:
    bench = _Bench()
    result = await run_workbench(
        {"operation": "Add", "file_name": "code_review_${now}.md", "source": "${(Agent).output}"},
        node_name="W",
        node_id="n1",
        view=_node_view(),
        workbench=bench,  # type: ignore[arg-type]
    )
    assert result.outcome == "pass"
    assert bench.added[0]["path"] == "code_review_2026-12-15T09_05_07Z.md"
    assert bench.added[0]["text"] == "review text"
    assert result.reason is not None
    assert result.reason.startswith("Note: 2 characters of the file name replaced by _")
    assert result.data is not None
    assert result.data["path"] == "code_review_2026-12-15T09_05_07Z.md"


async def test_the_note_names_a_cut_and_a_taken_name_together() -> None:
    bench = _Bench()
    view = _node_view()
    view.context.card["title"] = "q" * 200
    bench.taken.add("q" * 97 + ".md")
    result = await run_workbench(
        {"operation": "Add", "file_name": "${card.title}.md", "source": "x"},
        node_name="W",
        node_id="n1",
        view=view,
        workbench=bench,  # type: ignore[arg-type]
    )
    assert result.reason is not None
    assert "the file name was shortened to 100 characters" in result.reason
    assert "is taken in the Workbench" in result.reason
    assert "q" * 30 not in result.reason.replace("q" * 97 + ".md", "")


async def test_a_clean_name_leaves_the_reason_empty() -> None:
    bench = _Bench()
    result = await run_workbench(
        {"operation": "Add", "file_name": "${now:date}_${input.x}.md", "source": "x"},
        node_name="W",
        node_id="n1",
        view=_node_view(),
        workbench=bench,  # type: ignore[arg-type]
    )
    assert result.reason is None
    assert bench.added[0]["path"] == "2026-12-15_in-put.md"


async def test_remove_and_read_keep_the_name_of_a_file_that_is_there() -> None:
    """A path from List holds its slash and must still find its file (the node's own help names this use)."""
    view = _node_view()
    view.context.card["title"] = "notes/two.md"

    class Bench:
        async def remove(self, task_id: str, name: str) -> str:
            self.name = name
            return name

    bench = Bench()
    result = await run_workbench(
        {"operation": "Remove", "file_name": "${card.title}"},
        node_name="W",
        node_id="n1",
        view=view,
        workbench=bench,  # type: ignore[arg-type]
    )
    assert bench.name == "notes/two.md"
    assert result.reason is None


def test_a_value_that_is_the_path_of_a_file_that_is_there_keeps_its_folders_but_nothing_else_does() -> (
    None
):
    """The files of the Workbench rewritten one by one under their own names (ADR-123) need ``${loop.item.path}`` as it is."""
    safe = SafeName(known=frozenset({"notes/b.md"}))
    assert safe.value("notes/b.md") == "notes/b.md"
    assert safe.replaced == 0
    assert safe.value("notes/c.md") == "notes_c.md", (
        "a path that is not there is a value like any other"
    )
    assert safe.value("../x") == ".._x"
    assert safe.value("/etc/x") == "_etc_x"
    assert safe.replaced == 1 + 1 + 2


async def test_add_over_a_path_of_the_workbench_keeps_the_folder() -> None:
    bench = _Bench()
    bench.there = ["notes/b.md"]
    view = _node_view()
    view.context.card["title"] = "notes/b.md"
    result = await run_workbench(
        {"operation": "Add", "file_name": "${card.title}", "source": "x", "overwrite": True},
        node_name="W",
        node_id="n1",
        view=view,
        workbench=bench,  # type: ignore[arg-type]
    )
    assert bench.added[0]["path"] == "notes/b.md"
    assert result.reason is None
