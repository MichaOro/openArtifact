"""The chapter ``references`` (chapter 25) of the handbook: its pages and the four lookup pages in ``docs/handbook/lookup/``.

The lookup pages are tables of pointers, so the tests make them complete and keep them from drifting: the index of node kinds lists exactly the kinds
of the application's registry with their labels, groups and scopes; the index of features reaches every chapter page; every glossary term is on the page
it points to; every search word points to a page that has the handbook's word; every limit of the limit pages is on the page it names and equals the
constant of the code where there is one; every field of the personal settings is on the settings page; the example of the formats page is run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact import config, notifications
from openartifact.agents import keenable, mcp_client, render, tool_config
from openartifact.agents import schemas as agent_schemas
from openartifact.api import board_tools
from openartifact.assistant import limits as assistant_limits
from openartifact.assistant import tool as assistant_tool
from openartifact.config import Settings
from openartifact.credentials import store as credential_store
from openartifact.engine import (
    agent_turns,
    code_runner,
    conditions,
    context,
    fields,
    loops,
    postgres_runner,
    runner,
    snapshot,
)
from openartifact.engine import limits as run_limits
from openartifact.graph import context_sources
from openartifact.graph import node_types as node_types_module
from openartifact.graph.node_types import NODE_TYPES
from openartifact.guards import monitor
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.handbook_examples import Example, check_page, examples
from tests.handbook_pipeline_example import Spec, build_action, check_observed, run_action

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
LOOKUP = HANDBOOK / "lookup"

CHAPTER_PAGES = {
    "references": 2500,
    "references-limits": 2510,
    "references-limits-nodes": 2515,
    "references-settings": 2520,
    "references-formats": 2530,
}
LOOKUP_PAGES = {
    "lookup-feature-index": 2565,
    "lookup-node-index": 2560,
    "lookup-glossary": 2570,
    "lookup-search-words": 2580,
}

#: The words a page of the handbook never uses (the page test has the whole rule; the lookup pages are checked here once more, search words included).
FORBIDDEN = re.compile(r"#\d+|\b(?:review|findings?|audit|workflow)s?\b", re.IGNORECASE)


def _default(name: str) -> Any:
    """The default of a setting of the application as the code declares it (not what the environment of this test sets)."""
    return Settings.model_fields[name].default


def _path(page_id: str) -> Path:
    return (LOOKUP if page_id.startswith("lookup-") else HANDBOOK) / f"{page_id}.md"


def _text(page_id: str) -> str:
    return _path(page_id).read_text(encoding="utf-8")


def _norm(text: str) -> str:
    """Text as the limit tables compare it: no emphasis, no backticks, no thousands commas, lower case."""
    return re.sub(r"[*`,]", "", text).lower()


def _section(text: str, heading: str) -> str:
    """The text of the section called ``heading`` (a heading line without its ``#``) up to the next heading of the same or a higher level."""
    lines = text.split("\n")
    start = next(
        i for i, line in enumerate(lines) if re.match(rf"^#+\s+{re.escape(heading)}\s*$", line)
    )
    level = len(lines[start]) - len(lines[start].lstrip("#"))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        found = re.match(r"^(#+)\s", lines[i])
        if found and len(found.group(1)) <= level:
            end = i
            break
    return "\n".join(lines[start:end])


def _table_rows(text: str) -> list[list[str]]:
    """Like :func:`_rows`, but drops the header line of each table (the line before a separator line)."""
    out: list[list[str]] = []
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if set(following.replace("|", "").strip()) <= {"-", " ", ":"} and following.startswith("|"):
            continue  # a header line
        if set(line.replace("|", "").strip()) <= {"-", " ", ":"}:
            continue  # a separator line
        out.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return out


def _links(text: str) -> list[str]:
    return re.findall(r"\]\(([^)\s]+)\)", text)


def _target(link: str, base: Path) -> Path:
    return (base / link.split("#")[0]).resolve()


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the pages follow the contract


@pytest.mark.parametrize("page_id", sorted({**CHAPTER_PAGES, **LOOKUP_PAGES}))
def test_the_front_matter_follows_the_contract_of_the_handbook(page_id: str) -> None:
    meta = check_page(_path(page_id))
    order = {**CHAPTER_PAGES, **LOOKUP_PAGES}[page_id]
    assert (meta["id"], meta["order"]) == (page_id, order)
    assert 2500 <= order <= 2599


def test_the_lookup_pages_say_none_of_the_forbidden_words() -> None:
    for page_id in [*LOOKUP_PAGES, *CHAPTER_PAGES]:
        assert FORBIDDEN.findall(_text(page_id)) == [], page_id


def test_the_cover_page_and_the_task_index_list_the_chapter() -> None:
    cover = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    section = _section(cover, "25 Technical references and glossary")
    listed = {_target(link, HANDBOOK).stem for link in _links(section)}
    assert listed == set(CHAPTER_PAGES) | set(LOOKUP_PAGES)
    assert all(
        re.match(r"^- \[[^\]]+\]\([^)]+\)$", line) for line in section.split("\n")[2:] if line
    )
    assert "[Technical references and glossary](references.md)" in (
        HANDBOOK / "task-index.md"
    ).read_text(encoding="utf-8")


def test_the_chapter_page_lists_every_page_of_the_chapter() -> None:
    text = _text("references")
    linked = {_target(link, HANDBOOK).stem for link in _links(text)}
    assert (set(CHAPTER_PAGES) | set(LOOKUP_PAGES)) - {"references"} <= linked
    assert "## I want to ..." in text


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the index of node kinds


def _where(node: Any) -> str:
    if list(node.purposes) == ["guard"]:
        return "Guard actions only"
    scopes = sorted(scope.value for scope in node.scopes)
    if tuple(scopes) == ("action", "pipeline") and node.pipeline_places == {"stage", "line"}:
        return "Action editor, stage and line of the pipeline editor"
    return {
        ("action",): "Action editor",
        ("pipeline",): "Pipeline editor",
        ("action", "pipeline"): "Pipeline editor and action editor",
    }[tuple(scopes)]


def test_the_node_index_lists_exactly_the_kinds_of_the_registry() -> None:
    section = _section(_text("lookup-node-index"), "The kinds")
    rows = _table_rows(section)
    stored = [row[1].strip("`") for row in rows]
    assert stored == [str(kind) for kind in NODE_TYPES], (
        "the kinds and their order are the registry's"
    )
    assert len(stored) == len(set(stored))


def test_the_labels_groups_and_places_of_the_node_index_are_the_manifests() -> None:
    rows = _table_rows(_section(_text("lookup-node-index"), "The kinds"))
    for label, stored, group, used, _page in rows:
        node = NODE_TYPES[stored.strip("`")]
        assert label == node.label, stored
        assert group == (node.menu["group"] if node.menu else "(none)"), stored
        assert used == _where(node), stored


def test_every_link_of_the_node_index_exists_and_the_kind_pages_name_their_label() -> None:
    text = _text("lookup-node-index")
    for link in _links(text):
        assert _target(link, LOOKUP).exists(), link
    for label, stored, _group, _used, page in _table_rows(_section(text, "The kinds")):
        targets = [_target(link, LOOKUP) for link in _links(page)]
        assert targets, stored
        body = " ".join(target.read_text(encoding="utf-8").lower() for target in targets)
        assert label.lower() in body, f"{label} is not on {page}"


def test_the_menu_groups_of_the_node_index_are_those_of_the_menu_manifest() -> None:
    menu = yaml.safe_load(
        (ROOT / "openartifact" / "graph" / "nodes" / "_menu.yaml").read_text(encoding="utf-8")
    )
    section = _section(_text("lookup-node-index"), "Where the groups are explained")
    named = {name.strip() for row in _table_rows(section) for name in row[0].split(",")}
    assert named == set(menu["groups"])
    used = {node.menu["group"] for node in NODE_TYPES.values() if node.menu}
    assert used == set(menu["groups"])


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the index of features


def _chapter_pages() -> list[str]:
    """The chapter page of every chapter of the cover page: the first link of each ``## N Title`` section."""
    cover = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    pages: list[str] = []
    for found in re.finditer(r"^## (\d+) .*$", cover, re.MULTILINE):
        section = _section(cover, found.group(0)[3:])
        pages.append(_target(_links(section)[0], HANDBOOK).stem)
    return pages


def test_every_link_of_the_feature_index_exists() -> None:
    for link in _links(_text("lookup-feature-index")):
        assert _target(link, LOOKUP).exists(), link


def test_every_chapter_page_is_reachable_from_the_feature_index() -> None:
    reached = {_target(link, LOOKUP).stem for link in _links(_text("lookup-feature-index"))}
    chapters = _chapter_pages()
    assert {"pipelines", "graph-editor", "actions", "troubleshooting", "references"} <= set(
        chapters
    )
    assert set(chapters) <= reached, sorted(set(chapters) - reached)


def test_the_feature_index_names_the_pages_of_the_application() -> None:
    text = _text("lookup-feature-index")
    for name in (
        "Board",
        "Pipeline",
        "Actions",
        "Guards",
        "Agents",
        "Executions",
        "Credentials",
        "LLM providers",
    ):
        assert f"**{name}**" in text or name in text, name


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the glossary

GLOSSARY_REQUIRED = [
    "artifact", "card", "lane", "pipeline", "stage", "action", "action definition", "execution node", "run",
    "execution", "step", "trigger", "guard", "consequence", "reference", "run context", "variable", "secret",
    "credential", "provider", "model", "tool", "runtime", "dry run", "draft", "published version", "failure kind",
    "workbench",
]  # fmt: skip


def test_every_term_of_the_glossary_is_on_the_page_it_points_to() -> None:
    rows = _table_rows(_section(_text("lookup-glossary"), "Glossary"))
    terms = [row[0] for row in rows if len(row) == 3]
    assert terms, "no terms"
    for term, meaning, page in (row for row in rows if len(row) == 3):
        links = _links(page)
        assert len(links) == 1, term
        target = _target(links[0], LOOKUP)
        assert target.exists(), term
        assert term.lower() in target.read_text(encoding="utf-8").lower(), (
            f"{term} is not on {links[0]}"
        )
        assert meaning.endswith("."), term
    assert terms == sorted(terms, key=str.lower), "the terms are in alphabetical order"
    assert len(terms) == len({term.lower() for term in terms})


def test_the_glossary_has_the_terms_the_handbook_needs() -> None:
    rows = _table_rows(_text("lookup-glossary"))
    have = {row[0].lower() for row in rows}
    assert set(GLOSSARY_REQUIRED) <= have, sorted(set(GLOSSARY_REQUIRED) - have)


def test_the_glossary_says_the_same_as_the_words_table_of_getting_started() -> None:
    glossary = {row[0].lower(): row[1] for row in _table_rows(_text("lookup-glossary"))}
    assert (
        "Where a card is now" in glossary["run"]
        or "Where a card is now" in glossary["run"].capitalize()
    )
    assert glossary["run"].startswith("Where a card is now in its pipeline")
    assert glossary["execution"].startswith("The record of one start")
    assert glossary["card"].startswith("An artifact")


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the search words

SEARCH_REQUIRED = [
    "job",
    "task",
    "flow chart",
    "secret key",
    "API key",
    "LLM",
    "cron",
    "webhook",
    "log",
]


def _search_rows() -> list[tuple[str, str, str]]:
    rows = [
        row for row in _table_rows(_text("lookup-search-words")) if len(row) == 3 and "](" in row[2]
    ]
    return [(row[0], row[1], row[2]) for row in rows]


def test_every_search_word_leads_to_a_page_that_has_the_handbook_word() -> None:
    rows = _search_rows()
    assert len(rows) > 60
    for typed, handbook, page in rows:
        links = _links(page)
        assert len(links) == 1, typed
        target = _target(links[0], LOOKUP)
        assert target.exists(), typed
        words = re.findall(r"\*\*(.+?)\*\*", handbook)
        assert words, f"{typed}: no bold word of the handbook"
        body = target.read_text(encoding="utf-8").lower()
        for word in words:
            assert word.lower() in body, f"{word} is not on {links[0]} ({typed})"


def test_the_search_words_of_the_task_are_there() -> None:
    typed = " ".join(row[0] for row in _search_rows()).lower()
    for word in SEARCH_REQUIRED:
        assert re.search(rf"(^|[ ,]){re.escape(word.lower())}(,|$| )", typed), word


def test_what_the_product_does_not_have_is_said_by_the_page_it_links() -> None:
    by_word = {typed: (handbook, page) for typed, handbook, page in _search_rows()}
    cron = next(v for k, v in by_word.items() if k.startswith("cron"))
    assert "the product has none" in cron[0]
    starting = (HANDBOOK / "pipelines-starting.md").read_text(encoding="utf-8")
    assert "a clock or a schedule (there is none)" in starting
    assert "the product has no webhook" in starting
    assert "pipelines-starting.md" in cron[1]
    webhook = next(v for k, v in by_word.items() if k.startswith("webhook"))
    assert "pipelines-starting.md" in webhook[1]
    monitoring = (HANDBOOK / "executions-monitoring.md").read_text(encoding="utf-8")
    assert "**no dashboard** of charts, no cost or usage page and no log viewer" in monitoring
    graph = (HANDBOOK / "graph-editor.md").read_text(encoding="utf-8")
    assert "The editor has no undo and no redo" in graph


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the limits

#: Rows whose value alone would match anywhere on the page: the text that must stand on the page instead (compared as the tables compare).
NEEDLES = {
    "What the model reads of a tool result": "Tool result limit: 100000 characters unless you set it, with no upper limit",
    "Inputs of a Trigger": "Inputs of a Trigger | 30",
    "Build Context: sources": "Sources | 9",
    "Default size of a Build Context package": "takes the Default size of a Build Context package, and neither setting can be more than the Size of a value kept whole",
    "Agents": "Agents | 500",
    "Inputs of an agent": "Inputs per agent | 30",
    "Fields of an answer format": "Fields of an answer format | 30",
    "Max turns of Claude Code": "200; 3600 s",
    "Time limit of an external run": "200; 3600 s",
    "Firings of one guard on one scope in one run": "Firings of one guard on one scope in one run | 20",
    "Guards in the library": "Guards in the library | 1,000",
    "Guards attached to one place": "Guards attached to one pipeline or action definition | 100",
    "Escalation steps": "Escalation steps | 10",
    "Tests in a condition": "Tests in a condition | 50",
    "Firings kept in the state of a run": "Firings kept in the state of a run | 100",
}

#: The limits that are a constant (or a default of the settings) of the code: ``What -> [(the constant, the number the page states)]``.
_LIMITS = run_limits
CODE = {
    "Output of a node kept in the run": [(context.NODE_OUTPUT_LIMIT_BYTES, 4 * 1024)],
    "`data` of a Code node": [(code_runner.MAX_DATA_JSON_CHARS, 1048576)],
    "Values of an Edit Fields node kept as `data`": [(fields.DATA_COPY_LIMIT_BYTES, 32 * 1024)],
    "All variables of a run": [(context.VARS_LIMIT_BYTES, 32 * 1024)],
    "Variables of one node": [(context.MAX_VARS, 100), (fields.MAX_FIELDS, 100)],
    "A content text (a setting, a text input, a comment)": [(BODY_MAX_LENGTH, 100_000)],
    "The inputs of one action together": [(context.INPUTS_LIMIT_BYTES, 8 * 1024 * 1024), (_default("run_inputs_max_bytes"), 8 * 1024 * 1024)],
    "The run context": [(context.CONTEXT_LIMIT_BYTES, 64 * 1024)],
    "Files of one node": [
        (_LIMITS.WORKBENCH_MAX_FILES_DEFAULT, 50),
        (_LIMITS.WORKBENCH_MAX_FILE_KIB_DEFAULT, 1024),
        (_LIMITS.WORKBENCH_MAX_TOTAL_KIB_DEFAULT, 5 * 1024),
    ],
    "A list": [(_LIMITS.LIST_MAX_ITEMS_DEFAULT, 200)],
    "Pipelines that call each other": [(snapshot.MAX_NESTING, 5)],
    "Steps of one execution": [
        (_LIMITS.MAX_STEPS_DEFAULT, 1000),
        (_LIMITS.MAX_STEPS_MIN, 10),
        (_LIMITS.MAX_STEPS_MAX, 100_000),
    ],
    "Tries of Retry on fail": [(node_types_module.RETRY_MAX_TRIES, 10)],
    "Wait between tries": [(node_types_module.RETRY_MAX_WAIT_MS, 10 * 60 * 1000)],
    "Waiting for one node, all tries together": [(node_types_module.RETRY_MAX_TOTAL_WAIT_MS, 30 * 60 * 1000)],
    "Time limit per execution": [(_LIMITS.TIME_LIMIT_MIN, 0), (_LIMITS.TIME_LIMIT_MAX, 10_080)],
    "Items per list": [(_LIMITS.LIST_MAX_ITEMS_MIN, 1), (_LIMITS.LIST_MAX_ITEMS_MAX, 1000)],
    "Rounds per Repeat": [(_LIMITS.LOOP_MAX_ROUNDS_MIN, 1), (_LIMITS.LOOP_MAX_ROUNDS_MAX, 1000)],
    "Workbench files": [(_LIMITS.WORKBENCH_MAX_FILES_MIN, 1), (_LIMITS.WORKBENCH_MAX_FILES_MAX, 1000)],
    "Workbench file size": [(_LIMITS.WORKBENCH_MAX_FILE_KIB_MIN, 1), (_LIMITS.WORKBENCH_MAX_FILE_KIB_MAX, 10_240)],
    "Workbench total size": [
        (_LIMITS.WORKBENCH_MAX_TOTAL_KIB_MIN, 1),
        (_LIMITS.WORKBENCH_MAX_TOTAL_KIB_MAX, 102_400),
    ],
    "Content length": [(_LIMITS.CONTENT_MAX_CHARS_MIN, 100_000), (_LIMITS.CONTENT_MAX_CHARS_MAX, 250_000), (_LIMITS.CONTENT_MAX_CHARS_DEFAULT, 100_000)],
    "Size of a value kept whole": [(_LIMITS.VALUE_MAX_KIB_MIN, 960), (_LIMITS.VALUE_MAX_KIB_MAX, 2048), (_LIMITS.VALUE_MAX_KIB_DEFAULT, 960)],
    "Default size of a Build Context package": [(_LIMITS.CONTEXT_DEFAULT_KIB_MIN, 1), (_LIMITS.CONTEXT_DEFAULT_KIB_DEFAULT, 960)],
    "Executions at the same time (operator)": [(_default("max_concurrent_runs"), 8)],
    "Stored output of one step": [(runner.RESULT_OUTPUT_LIMIT_CHARS, 960 * 1024)],
    "Stored outputs of one execution": [(runner.RUN_OUTPUT_LIMIT_CHARS, 1024 * 1024)],
    "Agent rounds of one execution": [(agent_turns.RUN_BYTES, 8 * 1024 * 1024)],
    "Executions kept per card": [(_default("execution_history_default_keep"), 50)],
    "Body of a card": [(BODY_MAX_LENGTH, 100_000)],
    "Cards in one bulk call of the MCP server": [(board_tools.BULK_MAX, 50)],
    "Text of a notification": [(notifications.TEXT_LIMIT, 200)],
    "Request body of the API": [(_default("max_request_bytes"), 8 * 1024 * 1024)],
    "A session": [(_default("session_max_days"), 30)],
    "Idle time of a session": [(_default("session_idle_minutes"), 7 * 24 * 60)],
    "A credential value": [(credential_store.MAX_VALUE_BYTES, 8 * 1024)],
    "Open live streams": [(_default("max_sse_subscribers"), 50)],
    "Timer": [(node_types_module.TIMER_MAX_SECONDS, 86400)],
    "Execute Command: memory": [(_default("code_memory_limit_mb"), 512)],
    "HTTP request: size of the answer": [(_default("http_response_limit_bytes"), 1024 * 1024)],
    "If: conditions": [(conditions.MAX_CONDITIONS, 200)],
    "If: levels of groups": [(conditions.MAX_DEPTH, 10)],
    "If: text of a condition": [(conditions.MAX_VALUE_LENGTH, 500)],
    "For Each and Repeat: longest time": [(loops.DEFAULT_MAX_MINUTES, 60)],
    "Repeat: most rounds": [(loops.DEFAULT_MAX_ROUNDS, 5), (loops.MAX_ROUNDS_SETTING_LIMIT, 100)],
    "Build Context: sources": [(context_sources.MAX_SOURCES, 9)],
    "Postgres, SQLite: rows kept": [(postgres_runner.RESULT_LIMIT_BYTES, 960 * 1024)],
    "MCP Client: pages of tools read": [(mcp_client.MAX_TOOL_PAGES, 20)],
    "MCP Client: names under Tools": [(tool_config.MAX_TOOL_NAMES, 200)],
    "Keenable Search: most results": [(keenable.MAX_RESULTS, 10)],
    "Keenable Search: a page read": [(keenable.PAGE_CHARS, 50000)],
    "Agents": [(agent_schemas.MAX_AGENTS, 500)],
    "Name of an agent": [(agent_schemas.NAME_MAX, 100)],
    "Inputs of an agent": [(agent_schemas.MAX_INPUTS, 30), (render.MAPPING_MAX_LINES, 30)],
    "Shortest interval": [(_default("guard_min_interval_seconds"), 30)],
    "Firings of one guard on one scope in one run": [(_default("guard_max_firings"), 20)],
    "Time a guard may take": [(_default("guard_timeout_seconds"), 600)],
    "Firings kept in the state of a run": [(monitor.MAX_FIRINGS_KEPT, 100)],
    "Write calls in one conversation": [(assistant_tool.WRITE_LIMIT, 30)],
    "Cards in one call of the assistant": [(assistant_limits.ASSISTANT_BULK_MAX, 10)],
}  # fmt: skip


def _limit_rows() -> list[tuple[str, str, str, str]]:
    """``(what, limit, page id, page text)`` of every row of both limit pages."""
    found: list[tuple[str, str, str, str]] = []
    for page_id in ("references-limits", "references-limits-nodes"):
        for row in _table_rows(_text(page_id)):
            if len(row) != 3 or "](" not in row[2]:
                continue
            link = _links(row[2])[0]
            target = _target(link, HANDBOOK)
            assert target.exists(), f"{page_id}: {link}"
            found.append((row[0], row[1], target.stem, target.read_text(encoding="utf-8")))
    return found


def test_every_limit_is_stated_on_the_page_its_row_names() -> None:
    rows = _limit_rows()
    assert len(rows) > 120
    for what, value, page_id, text in rows:
        needle = NEEDLES.get(what, value)
        assert _norm(needle) in _norm(text), f"{what}: '{needle}' is not on {page_id}"


def test_the_limits_that_have_a_constant_equal_it() -> None:
    names = {row[0] for row in _limit_rows()}
    assert set(CODE) <= names, sorted(set(CODE) - names)
    for what, pairs in CODE.items():
        for actual, expected in pairs:
            assert actual == expected, f"{what}: the code says {actual}, the page {expected}"
    assert len(CODE) > 50


def test_the_needles_name_rows_of_the_limit_pages() -> None:
    names = {row[0] for row in _limit_rows()}
    assert set(NEEDLES) <= names


def test_a_row_of_the_limit_pages_is_listed_once() -> None:
    names = [row[0] for row in _limit_rows()]
    assert len(names) == len(set(names))


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# the settings areas


def _personal() -> dict[str, Any]:
    loaded = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "personal.yaml").read_text(encoding="utf-8")
    )
    assert isinstance(loaded, dict)
    return loaded


def _english() -> dict[str, str]:
    loaded = json.loads(
        (ROOT / "openartifact" / "i18n" / "locales" / "en.json").read_text(encoding="utf-8")
    )
    return {str(k): str(v) for k, v in loaded.items()}


def _bold(cell: str) -> list[str]:
    return re.findall(r"\*\*(.+?)\*\*", cell)


def test_every_field_of_the_general_tab_is_on_the_page_in_its_section() -> None:
    form = _personal()
    expected: dict[str, set[str]] = {}
    for section in form["sections"]:
        if section["tab"] == "general":
            expected[section["title"]] = {field["label"] for field in section["fields"]}
    rows = _table_rows(_section(_text("references-settings"), "The tab General"))
    found: dict[str, set[str]] = {}
    for row in rows:
        if len(row) == 3:
            found.setdefault(row[0], set()).update(_bold(row[1]))
    assert found == expected


def test_every_field_of_the_data_storage_tab_is_on_the_page() -> None:
    form = _personal()
    expected = {
        field["label"]
        for section in form["sections"]
        if section["tab"] == "storage"
        for field in section["fields"]
    }
    section = _section(_text("references-settings"), "The tab Data storage")
    found = set(_bold(section)) - {"Preview", "Clean now", "Shrink database"}
    assert found == expected
    assert {"Preview", "Clean now", "Shrink database"} <= set(_bold(section))
    english = _english()
    assert (
        english["storage.preview"],
        english["storage.clean_now"],
        english["storage.shrink"],
    ) == (
        "Preview",
        "Clean now",
        "Shrink database",
    )


def test_the_tabs_of_the_personal_page_are_the_ones_the_page_names() -> None:
    english = _english()
    intro = _section(_text("references-settings"), "Settings > Personal")
    for key in ("tab_general", "tab_storage", "tab_execution", "tab_runtimes"):
        assert f"**{english[f'settings.personal_page.{key}']}**" in intro
    assert f"**{english['settings.assistant.tab']}**" in intro
    source = (ROOT / "openartifact" / "ui" / "regions" / "settings.py").read_text(encoding="utf-8")
    order = re.findall(r'\("(\w+)", \d+\)', source.split("TABS = (")[1].split("\n)")[0])
    assert order[:5] == ["general", "storage", "execution", "runtimes", "assistant"]
    tabs = re.findall(
        r"\*\*(General|Data storage|Execution|Runtimes|Assistant)\*\*",
        intro.split("\n")[2].split(". ")[0],
    )
    assert tabs == ["General", "Data storage", "Execution", "Runtimes", "Assistant"]


def test_every_field_of_the_execution_tab_has_the_label_the_page_shows() -> None:
    english = _english()
    section = _section(_text("references-settings"), "The tab Execution")
    labels = {
        english[f"run_limits.{key}"]
        for key in (
            "steps_per_execution",
            "time_limit_per_execution",
            "items_per_list",
            "rounds_per_repeat",
            "workbench_files",
            "workbench_file_size",
            "workbench_total_size",
            "value_size",
            "context_default",
            "request_size",
            "inputs_of_a_call",
        )
    }
    assert labels <= set(_bold(section))
    assert english["run_limits.runs_at_the_same_time"] == "Runs at the same time:"
    assert "**Runs at the same time**" in section


def test_every_field_of_the_assistant_tab_is_on_the_page() -> None:
    form = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "assistant.yaml").read_text(encoding="utf-8")
    )
    rows = _table_rows(_section(_text("references-settings"), "The tab Assistant"))
    found: dict[str, set[str]] = {}
    for row in rows:
        if len(row) == 3:
            found.setdefault(row[0], set()).update(_bold(row[1]))
    for section in form["sections"]:
        assert found[section["title"]] == {field["label"] for field in section["fields"]}
    assert found["Handbook"] == {"Update handbook"}


def test_the_pages_of_settings_are_the_entries_of_the_navigation() -> None:
    english = _english()
    source = (ROOT / "openartifact" / "distribution.py").read_text(encoding="utf-8")
    section = _section(_text("references-settings"), "The pages of Settings")
    rows = {row[0].strip("*"): row[1].strip("`") for row in _table_rows(section) if len(row) == 4}
    assert rows == {
        english["nav.providers.label"]: "/settings/providers",
        english["nav.credentials.label"]: "/settings/credentials",
        english["nav.personal.label"]: "/settings/personal",
    }
    for address in rows.values():
        assert f'"{address}"' in source
    assert english["nav.settings.label"] == "Settings"


def _default_cell(value: Any) -> str:
    if value is None or value == "":
        return "none or empty"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


def test_the_settings_of_the_operator_exist_and_have_the_default_the_page_states() -> None:
    rows = _table_rows(_section(_text("references-settings"), "Settings of the operator"))
    rows = [row for row in rows if len(row) == 4]
    assert len(rows) > 25
    for variable, default, _meaning, page in rows:
        name = variable.strip("`")
        assert name.startswith("OPENARTIFACT_")
        field = name.removeprefix("OPENARTIFACT_").lower()
        assert field in Settings.model_fields, name
        actual = _default_cell(_default(field))
        if name == "OPENARTIFACT_SECRET_KEY":
            # the code has a placeholder that is no key: stored credentials need a key of the operator's own
            assert actual == config.DEFAULT_SECRET_KEY
            assert default == "no key of its own"
        elif actual == "none or empty":
            assert default in ("none", "empty"), name
        else:
            assert default.strip("`") == actual, f"{name}: {default} / {actual}"
        target = _target(_links(page)[0], HANDBOOK)
        assert target.exists(), name
        body = target.read_text(encoding="utf-8")
        assert (
            name in body
            or name.rsplit("_", 1)[0] in body
            or name in ("OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS",)
            or field in body.lower()
        ), f"{name} is not on {page}"


def test_the_variables_of_the_operator_are_on_the_page_that_the_row_names() -> None:
    rows = [
        row
        for row in _table_rows(_section(_text("references-settings"), "Settings of the operator"))
        if len(row) == 4
    ]
    for variable, _default, _meaning, page in rows:
        name = variable.strip("`")
        body = _target(_links(page)[0], HANDBOOK).read_text(encoding="utf-8")
        found = name in body
        if not found:
            # the page may name the whole family, such as ``OPENARTIFACT_CODE_MEMORY_LIMIT_MB``, ``..._PROCESS_LIMIT``
            found = name.removeprefix("OPENARTIFACT_") in body or name.split("_")[1] in body
        assert found, f"{name} is not on {page}"


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# formats

FORMATS = HANDBOOK / "references-formats.md"
EXAMPLES = examples(FORMATS)
SET: tuple[str, dict[str, Any]] = ("set", {})
JSON: tuple[str, dict[str, Any]] = ("set", {"mode": "json"})


def test_the_example_of_the_formats_page_gives_the_output_the_page_states(
    client: TestClient,
) -> None:
    spec: Spec = {"Fill": JSON, "Use": SET}
    example: Example = EXAMPLES["formats"]
    action = build_action(client, example, spec, "Formats")
    run = run_action(client, action, title="Item")
    assert check_observed(example, run) == 1


def test_the_prefixes_of_a_reference_are_the_ones_of_the_syntax_page() -> None:
    def prefixes(text: str) -> set[str]:
        return {
            row[0].strip("`")
            for row in _table_rows(text)
            if row and re.match(r"^`[a-z:.(]+`$", row[0])
        }

    syntax = (HANDBOOK / "expressions-syntax.md").read_text(encoding="utf-8")
    here = prefixes(_section(FORMATS.read_text(encoding="utf-8"), "The syntax of a reference"))
    wanted = prefixes(_section(syntax, "The shape"))
    assert here <= wanted
    assert {"card.", "var.", "input.", "loop.", "now", "node:", "(", "secret:"} == here
    fields_line = "`output`, `exit_code`, `outcome`, `reason`, `success`, `attempts`, `duration_ms`, `error_kind`, `data` or `file:PATH`"
    assert fields_line in FORMATS.read_text(encoding="utf-8")
    assert fields_line in syntax
    assert "at most 8 parts deep" in syntax


def test_the_json_shape_of_a_code_result_is_the_one_of_the_code_node_page() -> None:
    page = (HANDBOOK / "code-node.md").read_text(encoding="utf-8")
    shape = FORMATS.read_text(encoding="utf-8")
    for fact in (
        "`result` is a dictionary with up to three keys",
        "at most 1048576 characters (1 Mi) as JSON",
        'each `{"path": ..., "content": ...}`',
    ):
        assert fact in page
    assert "Only these three keys are accepted" in shape
    assert code_runner.MAX_DATA_JSON_CHARS == 1048576


def test_the_ports_of_the_notation_are_stored_names_of_the_registry() -> None:
    ports: set[str] = set()
    for node in NODE_TYPES.values():
        ports |= {str(name) for name in node.input_names()} | {
            str(name) for name in node.output_names()
        }
    for name in ("pass", "not_pass", "fail", "in", "out", "each", "next", "tools", "start", "end"):
        assert name in ports, name
