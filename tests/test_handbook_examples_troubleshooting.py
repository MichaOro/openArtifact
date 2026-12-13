"""The chapter ``troubleshooting`` of the handbook (``docs/handbook/troubleshooting*.md``): the front matter of every page follows the contract, the
example of the page about finding the cause gives the output it states, a start the pages say is refused is refused with the words of the pages, and
every message the pages quote is a message of the application: the index of messages lists only messages that stand in the sources of the application
(or its texts file) and in the page it links to."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.version import __version__
from tests.handbook_examples import check_page, examples
from tests.handbook_pipeline_example import Spec, build_action, check_observed, run_action, step_of
from tests.helpers import make_task, slow_pipeline

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
SOURCES = ROOT / "openartifact"
PAGES = {
    "troubleshooting": 2400,
    "troubleshooting-diagnose": 2410,
    "troubleshooting-starting": 2420,
    "troubleshooting-runs": 2430,
    "troubleshooting-data": 2440,
    "troubleshooting-agents": 2450,
    "troubleshooting-editor": 2460,
    "troubleshooting-connections": 2470,
    "troubleshooting-messages": 2480,
}

#: What changes in a message: a placeholder of the page, a number, a quoted name, a group in brackets, a name with an underscore or a slash and the
#: rest of a longer text. A message is found in the sources when each piece between them stands there.
_DYNAMIC = re.compile(
    r"\b(?:NAME|N|M|P|X|REASON|STATUS|SCOPE|ID)\b|\.\.\.|\$\{[^}]*\}|\d+|'[^']*'|\"[^\"]*\"|\([^)]*\)|\w+_\w+(?:_\w+)*|\w+/\w+"
)
#: A message that the application builds from parts in different places: the pieces that must stand in the sources, instead of what the page writes.
PIECES: dict[str, list[str]] = {
    "The limit of 2 iterations was reached": ["the limit of", "iterations", "was reached"],
    "Note: Tool NAME: X not offered (it changes something and Allow writes is off)": [
        "not offered (it changes something and allow writes is off)"
    ],
    "The runtime Claude Code cannot use tool nodes: ...": ["cannot use tool nodes"],
    "The limit of N iterations was reached": ["the limit of", "iterations", "was reached"],
    "The token budget of N tokens was reached": ["the token budget of", "tokens", "was reached"],
    "The time limit of N s was reached": ["the time limit of", "was reached"],
    "Put values in with $1, $2 and the Values list; a ${...} reference is never made part of the query text": [
        "put values in with",
        "reference is never",
    ],
    "The JSON is not valid (line 2, column 14): Expecting value": ["the json is not valid"],
    "Note: the limit of N iterations was reached": ["the limit of", "iterations", "was reached"],
    "Create comment is off: turn on 'Allow comments' on the node": ["is off: turn on"],
    "Could not connect to the database: the user or the password was refused": [
        "could not connect to the database:",
        "the user or the password was refused",
    ],
    "Invalid vars: the variables would exceed the limit of 32 KiB": [
        "the variables would exceed the limit of"
    ],
    "Note: the model stopped at its token limit, the answer may be incomplete": [
        "the model stopped at its token limit, the answer may be incomplete"
    ],
    "No progress: the same call with the same result 8 times in a row": [
        "no progress: the same call with the same result"
    ],
    "The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)": [
        "the execution took longer than its time limit of",
        "settings > personal > execution",
    ],
    "The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)": [
        "the pipeline does not come to an end: more than",
        "settings > personal > execution",
    ],
    "The run failed: ...": ["the run failed: {text}"],
    "Queued: position N. It starts by itself when a place is free.": [
        "queued: position {position}. it starts by itself when a place is free."
    ],
}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@cache
def _sources() -> str:
    """The text of every source file of the application that can hold a message, without the backslashes of its escapes."""
    parts = []
    for path in sorted(SOURCES.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".js", ".html", ".json", ".yaml", ".yml"}:
            parts.append(path.read_text(encoding="utf-8", errors="ignore").replace("\\", ""))
    return _squash("\n".join(parts))


def _text(page_id: str) -> str:
    return (HANDBOOK / f"{page_id}.md").read_text(encoding="utf-8")


def pieces_of(message: str) -> list[str]:
    """The pieces of ``message`` that must stand in the sources of the application."""
    if message in PIECES:
        return PIECES[message]
    cut = (_squash(p).strip(" :;,.") for p in _DYNAMIC.split(message))
    return [piece for piece in cut if len(piece) >= 8]


def _rows() -> list[tuple[str, str]]:
    """``(message, id of the page it links)`` for every row of the index of messages."""
    rows = []
    for line in _text("troubleshooting-messages").splitlines():
        found = re.match(r"^\| `(.+?)` \| \[[^\]]+\]\(([a-z0-9-]+)\.md\) \|$", line)
        if found:
            rows.append((found.group(1), found.group(2)))
    return rows


# ── the pages ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("page_id", "order"), sorted(PAGES.items()))
def test_the_front_matter_follows_the_contract_of_the_handbook(page_id: str, order: int) -> None:
    meta = check_page(HANDBOOK / f"{page_id}.md")
    assert (meta["id"], meta["order"]) == (page_id, order)


def test_the_chapter_has_exactly_these_pages_and_the_chapter_page_lists_them_all() -> None:
    found = {p.stem for p in HANDBOOK.glob("troubleshooting*.md")}
    assert found == set(PAGES)
    chapter = _text("troubleshooting")
    for page_id in PAGES:
        if page_id != "troubleshooting":
            assert f"]({page_id}.md)" in chapter, page_id


# ── the example of the page about finding the cause ──────────────────

PAGE = HANDBOOK / "troubleshooting-diagnose.md"
EXAMPLES = examples(PAGE)
SET: tuple[str, dict[str, object]] = ("set", {})


def test_the_node_set_to_continue_goes_on_and_the_next_node_writes_down_the_kind(
    client: TestClient,
) -> None:
    spec: Spec = {"Probe": ("set", {"on_failure": "continue"}), "Note": SET}
    action = build_action(client, EXAMPLES["probe"], spec, "Probe")
    run = run_action(client, action)
    assert check_observed(EXAMPLES["probe"], run) == 2
    probe = step_of(run, "Probe")
    assert (probe["outcome"], probe["error_kind"]) == ("fail", "invalid_input")
    for fact in ("**Continue**", "`${(Name).error_kind}`", "**Show error**", "`GET /health`"):
        assert fact in _text("troubleshooting-diagnose")


def test_the_version_stands_in_the_health_answer_and_at_the_foot_of_the_sidebar(
    client: TestClient,
) -> None:
    assert client.get("/health").json()["version"] == __version__
    assert (
        "v{{ app_version }}"
        in (ROOT / "openartifact/templates/components/sidebar.html").read_text()
    )
    assert "at the foot of the sidebar" in _text("troubleshooting-diagnose")


# ── what the pages say a start does ──────────────────────────────────


def test_a_second_start_of_a_card_with_a_run_is_refused_with_the_words_of_the_page(
    client: TestClient,
) -> None:
    slow = slow_pipeline(client)
    task = make_task(client)
    assert (
        client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": slow["id"]}).status_code
        == 201
    )
    again = client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": slow["id"]})
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "The artifact is already being processed",
    )
    assert "`The artifact is already being processed`" in _text("troubleshooting-starting")
    client.post(f"/api/tasks/{task['id']}/run/stop")


def test_the_texts_of_the_start_button_are_the_ones_the_page_quotes() -> None:
    texts = (SOURCES / "i18n" / "locales" / "en.json").read_text(encoding="utf-8")
    page = _text("troubleshooting-starting")
    for key in (
        "tasks.processing.choose_pipeline_first",
        "stop.start_disabled",
        "tasks.needs.refused",
        "tasks.processing.queued_at",
        "tasks.processing.pipelines_could_not_be_loaded",
        "tasks.processing.already_queued",
    ):
        assert key in texts, key
    for quoted in (
        "Choose a pipeline first",
        "Emergency stop is on: processing is stopped",
        "The start was refused: the card has no value for a field the pipeline needs. See Needed fields.",
        "Queued: position N. It starts by itself when a place is free.",
        "The pipelines could not be loaded.",
        "Needed fields",
        "Start processing",
        "Stop processing",
    ):
        assert quoted in page, quoted


# ── the messages ─────────────────────────────────────────────────────


def test_the_index_lists_messages_and_no_message_twice() -> None:
    rows = _rows()
    assert len(rows) >= 80
    messages = [message for message, _ in rows]
    assert len(messages) == len(set(messages))


@pytest.mark.parametrize(("message", "page_id"), _rows())
def test_a_message_of_the_index_is_one_of_the_application_and_the_linked_page_has_it(
    message: str, page_id: str
) -> None:
    for piece in pieces_of(message):
        assert piece in _sources(), f"{message!r}: {piece!r} stands nowhere in the application"
    assert (HANDBOOK / f"{page_id}.md").exists()
    assert _squash(message) in _squash(_text(page_id)), f"{page_id} does not hold {message!r}"


def test_a_message_the_symptom_pages_quote_in_full_is_one_of_the_application() -> None:
    """Every text in backticks of a symptom page that is a sentence (four words or more, no reference) stands in the sources."""
    checked = 0
    bad: list[str] = []
    for page_id in sorted(PAGES):
        if page_id in {"troubleshooting", "troubleshooting-messages"}:
            continue
        for span in re.findall(r"`([^`\n]+)`", _text(page_id)):
            words = span.split()
            if len(words) < 4 or span.startswith(("${", "OPENARTIFACT", "POST", "GET", "Error:")):
                continue
            if span in _OTHER_TEXT:
                continue
            bad.extend(
                f"{page_id}: {span!r}: {p!r}" for p in pieces_of(span) if p not in _sources()
            )
            checked += 1
    assert not bad, "\n".join(bad)
    assert checked >= 40


#: Backticked texts of the symptom pages that are not messages (a note the page itself writes, a value, a line of an example).
_OTHER_TEXT: set[str] = set()
