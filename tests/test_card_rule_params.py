"""The settings of a rule's *then* (ADR-071, ADR-097, ADR-098): what an action takes, which old shapes are still read and what is refused, each
in words that name the setting. Asked of the models themselves; the board's behaviour is in ``test_card_rules.py``."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from openartifact.tasks import card_rules
from openartifact.tasks.card_rules import Action, Rule

TONES = ("neutral", "green", "red")
#: A rule that holds for the cards of one state: a delete needs a condition (an empty one would hit every archived card).
WHEN: dict[str, Any] = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "state", "op": "is", "value": ["s1"]}],
}


# ── a hex colour and a tone ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "normal"),
    [("#2e7", "#22EE77"), ("2E7D32", "#2E7D32"), (" #abcdef ", "#ABCDEF")],
)
def test_a_hex_colour_is_written_in_one_way(value: str, normal: str) -> None:
    assert card_rules.normalise_hex(value) == normal


@pytest.mark.parametrize("value", ["#12", "#12345", "#gggggg", "", None, 5])
def test_a_colour_that_is_no_hex_is_refused_with_an_example(value: Any) -> None:
    with pytest.raises(
        ValueError, match=r"^a colour is written as #RGB or #RRGGBB \(for example #2E7D32\)$"
    ):
        card_rules.normalise_hex(value)


@pytest.mark.parametrize(
    ("tone", "hex_value", "current", "expected"),
    [
        (None, None, ("neutral", None), ("neutral", None)),
        ("green", None, ("neutral", None), ("green", None)),
        ("custom", "#2e7", ("neutral", None), ("custom", "#22EE77")),
        (
            None,
            None,
            ("custom", "#112233"),
            ("custom", "#112233"),
        ),  # a row keeps the colour of its own
        ("custom", None, ("custom", "#112233"), ("custom", "#112233")),
        ("green", None, ("custom", "#112233"), ("green", None)),  # another tone drops the colour
    ],
)
def test_a_tone_and_its_colour_are_kept_together(
    tone: str | None,
    hex_value: str | None,
    current: tuple[str, str | None],
    expected: tuple[str, str | None],
) -> None:
    assert card_rules.tone_and_colour(tone, hex_value, tones=TONES, current=current) == expected


@pytest.mark.parametrize(
    ("tone", "hex_value", "message"),
    [
        ("custom", None, r"^the tone 'custom' needs a hex colour \(for example #2E7D32\)$"),
        ("purple", None, r"^The tone is one of neutral, green, red, custom\.$"),
        ("green", "#fff", r"^a hex colour needs the tone 'custom'$"),
    ],
)
def test_a_tone_that_does_not_fit_its_colour_is_refused_in_words(
    tone: str, hex_value: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        card_rules.tone_and_colour(tone, hex_value, tones=TONES)


# ── the actions ──────────────────────────────────────────────────────


def _action(action: str, **params: Any) -> Action:
    return Action(action=action, params=params)


def _refused(action: str, message: str, **params: Any) -> None:
    with pytest.raises(ValidationError, match=message):
        Action(action=action, params=params)


def test_a_format_rule_keeps_the_colour_and_the_effects_that_are_on() -> None:
    action = _action(
        "format",
        title={"tone": "red", "bold": True, "italic": False},
        body={"tone": "custom", "hex": "#2e7", "underline": True},
    )
    assert action.params == {
        "title": {"tone": "red", "bold": True},
        "body": {"tone": "custom", "hex": "#22EE77", "underline": True},
    }
    assert _action("format", body={"strikethrough": True}).params == {
        "body": {"strikethrough": True}
    }


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"footer": {}}, r"format: unknown setting 'footer': use title, body"),
        ({"title": "bold"}, r"format: title is a group of settings"),
        ({"title": {"font": "x"}}, r"format: title: unknown setting 'font'"),
        ({"title": {"bold": "yes"}}, r"format title: bold is true or false"),
        ({"title": {"hex": "#fff"}}, r"format title: a hex colour needs the tone 'custom'"),
        ({"title": {"tone": "custom", "hex": "red"}}, r"format title: a colour is written as"),
        ({"title": {"tone": "purple"}}, r"format title: tone is one of "),
        (
            {"title": {"tone": "green", "hex": "#fff"}},
            r"format title: a hex colour needs the tone 'custom'",
        ),
        ({}, r"format: choose a colour or an effect for the title or the body"),
        ({"title": {"bold": False}}, r"format: choose a colour or an effect"),
    ],
)
def test_a_format_rule_that_says_nothing_or_something_wrong_is_refused(
    params: dict[str, Any], message: str
) -> None:
    _refused("format", message, **params)


def test_the_old_add_labels_is_read_as_labels_and_an_empty_list_takes_every_label_off() -> None:
    old = Action(action="add_labels", params={"labels": [" bug ", "bug", "idea"]})
    assert (old.action, old.params) == (
        "labels",
        {"labels": {"bug": "add", "idea": "add"}, "others": "keep"},
    )
    assert Action(action="add_labels", params={"labels": []}).params == {
        "labels": {},
        "others": "remove",
    }


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"labels": "bug"}, r"add_labels: name the labels as a list of ids"),
        ({"labels": ["ok", " "]}, r"add_labels: name the labels as a list of ids"),
        ({"labels": ["bug"], "others": "keep"}, r"add_labels: unknown parameter 'others'"),
    ],
)
def test_the_old_add_labels_with_something_wrong_is_refused_under_its_old_name(
    params: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        Action(action="add_labels", params=params)


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"labels": {"a": "add"}, "colour": 1}, r"labels: unknown parameter 'colour'"),
        ({"labels": ["a"]}, r"labels: name the labels as a map of label id to add or remove"),
        (
            {"labels": {f"l{i}": "add" for i in range(card_rules.MAX_RULE_LABELS + 1)}},
            rf"labels: name at most {card_rules.MAX_RULE_LABELS} labels",
        ),
        ({"labels": {" ": "add"}}, r"labels: a label is named by its id \(a text\)"),
        (
            {"labels": {"a": "toggle"}},
            r"labels: a label is put on \(add\) or taken off \(remove\), not 'toggle'",
        ),
        ({"labels": {"a": "add", " a ": "remove"}}, r"labels: the label 'a' is named twice"),
        ({"labels": {"a": "add"}, "others": "some"}, r"labels: others is keep or remove"),
        (
            {"labels": {}},
            r"labels: the rule has no effect: add or remove a label, or remove all others",
        ),
    ],
)
def test_a_labels_action_with_something_wrong_is_refused_in_words(
    params: dict[str, Any], message: str
) -> None:
    _refused("labels", message, **params)


def test_a_labels_action_keeps_its_map_trimmed_and_can_remove_all_the_others() -> None:
    assert _action("labels", labels={" a ": "add", "b": "remove"}).params == {
        "labels": {"a": "add", "b": "remove"},
        "others": "keep",
    }
    assert _action("labels", others="remove").params == {"labels": {}, "others": "remove"}


@pytest.mark.parametrize(
    ("action", "params", "message"),
    [
        ("nothing", {}, r"unknown action 'nothing': use set_done, archive"),
        ("label", {"text": " ", "tone": "green"}, r"label: give a text of 1 to 24 characters"),
        ("label", {"text": "x" * 25, "tone": "green"}, r"label: give a text of 1 to 24 characters"),
        ("label", {"text": "ok", "tone": "purple"}, r"label: tone is one of "),
        ("label", {"text": "ok", "tone": "green", "x": 1}, r"label: unknown parameter 'x'"),
        ("unmark", {"text": 5}, r"unmark: give a text of 1 to 24 characters"),
        ("unmark", {"text": "ok", "tone": "green"}, r"unmark: unknown parameter 'tone'"),
        ("colour", {"tone": "green", "mode": "glow"}, r"colour: mode is one of fill, border"),
        ("colour", {"tone": "green", "x": 1}, r"colour: unknown parameter 'x'"),
        ("phase", {"phase": "later"}, r"phase: the lane means one of backlog, in_progress, done"),
        ("set_state", {"state": " "}, r"set_state: name the state \(its id\)"),
        ("archive", {"x": 1}, r"archive: unknown parameter 'x'"),
    ],
)
def test_an_action_whose_settings_do_not_fit_it_is_refused_in_words(
    action: str, params: dict[str, Any], message: str
) -> None:
    _refused(action, message, **params)


def test_an_action_keeps_its_settings_trimmed_and_the_actions_without_settings_have_none() -> None:
    assert _action("label", text=" Hot ", tone="red").params == {"text": "Hot", "tone": "red"}
    assert _action("unmark", text=" Hot ").params == {"text": "Hot"}
    assert _action("colour", tone="green").params == {"tone": "green", "mode": "fill"}
    assert _action("colour", tone="custom", hex="#2e7", mode="border").params == {
        "tone": "custom",
        "hex": "#22EE77",
        "mode": "border",
    }
    assert _action("phase", phase="done").params == {"phase": "done"}
    assert _action("set_state", state=" s1 ").params == {"state": "s1"}
    assert _action("archive").params == {}


# ── the rule around them ─────────────────────────────────────────────


def test_a_rule_in_the_first_shape_becomes_one_action_and_a_delete_is_off_until_it_is_switched_on() -> (
    None
):
    rule = Rule.model_validate({"action": "archive", "params": {}})
    assert [a.action for a in rule.actions] == ["archive"] and rule.enabled is True
    delete = Rule.model_validate({"action": "delete", "params": {}, "when": WHEN})
    assert delete.enabled is False
    on = Rule.model_validate({"actions": [{"action": "delete"}], "enabled": True, "when": WHEN})
    assert on.enabled is True


def test_a_rule_in_both_shapes_at_once_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"actions"):
        Rule.model_validate({"action": "archive", "actions": [{"action": "archive"}]})


def test_the_name_of_a_rule_is_trimmed_and_an_empty_one_is_no_name() -> None:
    assert (
        Rule.model_validate({"actions": [{"action": "archive"}], "name": "  Old  "}).name == "Old"
    )
    assert Rule.model_validate({"actions": [{"action": "archive"}], "name": "  "}).name is None
    long = "x" * (card_rules.MAX_NAME + 1)
    with pytest.raises(
        ValidationError, match=rf"the name is at most {card_rules.MAX_NAME} characters"
    ):
        Rule.model_validate({"actions": [{"action": "archive"}], "name": long})
