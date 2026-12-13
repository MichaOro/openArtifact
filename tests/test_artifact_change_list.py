"""The list of changes of the Artifact node (ADR-111): what is refused when it is saved (``normalise``) and what when the node runs
(``run_problem``), each in plain words that name the row."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.graph import artifact_changes as changes
from openartifact.schemas_common import BODY_MAX_LENGTH


def _row(change: str, value: Any = "x", **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"change": change, **extra}
    if value is not None:
        row["value"] = value
    return row


# ── saving ───────────────────────────────────────────────────────────


def test_an_empty_list_is_stored_as_none_and_a_complete_one_is_kept_with_the_texts_trimmed_of_field_names() -> (
    None
):
    assert changes.normalise(None) == [] and changes.normalise("") == []
    stored = changes.normalise(
        [_row("title", "New"), _row("field", "v", field=" size "), _row("archive", None)]
    )
    assert stored == [
        {"change": "title", "value": "New"},
        {"change": "field", "field": "size", "value": "v"},
        {"change": "archive"},
    ]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("title", r"^Changes must be a list$"),
        ([_row("title")] * (changes.MAX_CHANGES + 1), rf"^At most {changes.MAX_CHANGES} changes$"),
        (["title"], r"^Change 1 must be an object$"),
        ([_row("title"), _row("nothing")], r"^Change 2: 'nothing' is no change$"),
        ([{"value": "x"}], r"^Change 1: 'None' is no change$"),
        ([_row("title"), _row("title")], r"^'Set title' can be in the list only once$"),
        ([_row("field", field=3)], r"^Change 1: the field name must be text$"),
        (
            [_row("field", field="n" * (changes.MAX_FIELD_NAME_CHARS + 1))],
            rf"^Change 1: a field name has at most {changes.MAX_FIELD_NAME_CHARS} characters$",
        ),
        (
            [_row("field", "a", field="size"), _row("field", "b", field=" size")],
            r"^The field 'size' is set twice$",
        ),
        ([_row("title", 5)], r"^Change 1: the value must be text$"),
        (
            [_row("title", "x" * (changes.MAX_VALUE_CHARS + 1))],
            rf"^Change 1: the value has at most {changes.MAX_VALUE_CHARS} characters$",
        ),
        (
            [_row("body", "x" * (changes.MAX_BODY_CHARS + 1))],
            # a content text names the setting that holds its length (ADR-178 addendum 3)
            rf"^Change 1: the value has at most {changes.MAX_BODY_CHARS} characters \(the content length, Settings > Personal > Execution, Content length\)$",
        ),
        ([_row("title", "a\x00b")], r"^Change 1: the value must not contain NUL characters$"),
        ([_row("title", "a\nb")], r"^Change 1: the value of 'Set title' is a single line$"),
        (
            [_row("add_label", "Bug"), _row("remove_label", " bug ")],
            r"^Label 'bug' is both added and removed$",
        ),
        (
            [_row("parent", "1"), _row("no_parent", None)],
            r"^'Set parent' and 'Remove parent' cannot both",
        ),
        (
            [_row("pin", None), _row("unpin", None)],
            r"^'Pin' and 'Unpin' cannot both be in the list$",
        ),
    ],
)
def test_a_list_that_cannot_be_stored_is_refused_with_the_row_named(
    value: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        changes.normalise(value)


def test_the_text_of_a_card_may_hold_several_lines_and_more_characters_than_other_values() -> None:
    body = "line\n" * 10 + "x" * (changes.MAX_VALUE_CHARS + 1)
    assert changes.normalise([_row("body", body)]) == [{"change": "body", "value": body}]


def test_the_value_of_a_text_field_may_have_the_standard_length_and_a_name_still_two_thousand() -> (
    None
):
    """A text field of an artifact holds a content string (ADR-142), so the change that sets it takes 100,000 characters; a lane, a state or a label is a name."""
    value = "v" * BODY_MAX_LENGTH
    assert changes.normalise([_row("field", value, field="notes")])[0]["value"] == value
    with pytest.raises(
        ValueError,
        match=rf"^Change 1: the value has at most {BODY_MAX_LENGTH} characters \(the content length, Settings > Personal > Execution, Content length\)$",
    ):
        changes.normalise([_row("field", value + "v", field="notes")])
    with pytest.raises(ValueError, match=r"^Change 1: the value has at most 2000 characters$"):
        changes.normalise([_row("state", "s" * 2001)])


def test_an_unfinished_row_is_stored_for_the_editor_and_refused_only_when_the_node_runs() -> None:
    stored = changes.normalise([_row("title", ""), {"change": "field"}])
    assert stored == [
        {"change": "title", "value": ""},
        {"change": "field", "field": "", "value": ""},
    ]
    assert changes.run_problem(stored, creating=False) == "Change 1: 'Set title' needs a value"


# ── running ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("rows", "creating", "problem"),
    [
        ([], False, "There is no change in the list"),
        (
            [_row("title"), _row("archive", None)],
            True,
            "Change 2: 'Archive' cannot be used when a card is created",
        ),
        ([_row("field", "v", field=" ")], False, "Change 1: 'Set field' needs the name of a field"),
        ([_row("lane", " ")], False, "Change 1: 'Move to lane' needs a value"),
        (
            [_row("stage", "Plan")],
            False,
            "'Set stage' and 'Set action' need 'Set pipeline' in the list too",
        ),
        (
            [_row("pipeline", "Build"), _row("action", "Draft")],
            False,
            "'Set action' needs 'Set stage' in the list too",
        ),
        ([_row("lane", "Done")], True, "A new card needs 'Set title' in the list"),
    ],
)
def test_a_list_that_cannot_be_done_says_why_in_plain_words(
    rows: list[dict[str, str]], creating: bool, problem: str
) -> None:
    assert changes.run_problem(rows, creating=creating) == problem


def test_a_complete_list_has_no_problem_and_an_empty_text_is_a_value_for_the_text_of_the_card() -> (
    None
):
    complete = [
        _row("title", "T"),
        _row("body", ""),
        _row("pipeline", "Build"),
        _row("stage", "Plan"),
    ]
    assert changes.run_problem(complete, creating=True) is None
    assert changes.run_problem([_row("archive", None)], creating=False) is None


def test_the_texts_of_a_list_are_its_values_and_its_field_names() -> None:
    rows = [_row("title", "T"), _row("field", "v", field="size"), _row("archive", None)]
    assert changes.texts_of(rows) == ["T", "v", "size"]
