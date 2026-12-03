"""What a node manifest may say (ADR-054): each rule of its models refuses a manifest that names something that does not exist, in words that name
the thing, so that a mistake in a YAML file is found when it loads and not in the editor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from openartifact.graph import manifest
from openartifact.graph.manifest import (
    CaptionSpec,
    EffectSpec,
    PortSpec,
    SettingSpec,
    UiSpec,
    VisibleWhen,
)


def _refused(model: Any, message: str, **fields: Any) -> None:
    with pytest.raises(ValidationError, match=message):
        model(**fields)


# ── ports ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({}, r"name one of fn, node or setting"),
        ({"fn": "switch_case_used", "node": "x"}, r"name one of fn, node or setting"),
        ({"setting": "mode"}, r"setting and equals belong together"),
        ({"fn": "switch_case_used", "equals": "a"}, r"setting and equals belong together"),
        ({"fn": "nothing"}, r"unknown function 'nothing': use switch_case_used"),
    ],
)
def test_a_port_is_shown_by_exactly_one_rule_and_a_rule_that_names_a_function_names_a_real_one(
    fields: dict[str, Any], message: str
) -> None:
    _refused(VisibleWhen, message, **fields)


def test_a_rule_that_names_a_setting_and_its_value_is_accepted() -> None:
    assert VisibleWhen(setting="mode", equals="a").equals == "a"
    assert VisibleWhen(fn="switch_case_used").fn == "switch_case_used"


def test_a_port_is_labelled_by_a_real_function_and_a_repeated_one_has_a_number_in_its_name() -> (
    None
):
    _refused(
        PortSpec, r"unknown label function 'nothing'", name="a", label="A", label_from="nothing"
    )
    _refused(PortSpec, r"a repeated port has \{n\} in its name", name="case", label="C", repeat=3)
    assert (
        PortSpec(name="case_{n}", label="C", repeat=3, label_from="switch_case_label").repeat == 3
    )


# ── settings ─────────────────────────────────────────────────────────


def _setting(**changes: Any) -> dict[str, Any]:
    return {"key": "mode", "label": "Mode", "type": "select", "options": ["a", "b"], **changes}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"key": None}, r"a setting needs key, label and type"),
        ({"help_doc": "no-such-doc"}, r"unknown help_doc 'no-such-doc': use "),
        ({"check": "no-such-rule"}, r"unknown rule 'no-such-rule': use "),
        (
            {"option_labels": {"a": "A", "z": "Z"}},
            r"option_labels names options that do not exist: z",
        ),
        ({"disabled_options": ["y", "b"]}, r"disabled_options names options that do not exist: y"),
        (
            {"options_by": {"setting": "other", "map": {"x": ["a", "q"], "y": ["b"]}}},
            r"options_by names options that do not exist: q",
        ),
    ],
)
def test_a_setting_that_names_what_does_not_exist_is_refused_with_the_name(
    changes: dict[str, Any], message: str
) -> None:
    _refused(SettingSpec, message, **_setting(**changes))


def test_a_setting_that_takes_the_rest_from_a_shared_snippet_needs_only_its_name() -> None:
    assert SettingSpec(use="timeout").use == "timeout"
    assert SettingSpec(**_setting(option_labels={"a": "A"}, disabled_options=["b"])).options == [
        "a",
        "b",
    ]


# ── the card ─────────────────────────────────────────────────────────


def test_a_caption_is_a_template_or_a_function_and_its_filters_exist() -> None:
    _refused(CaptionSpec, r"name either template or fn")
    _refused(CaptionSpec, r"name either template or fn", template="x", fn="if_summary")
    _refused(CaptionSpec, r"unknown caption function 'nothing'", fn="nothing")
    _refused(CaptionSpec, r"unknown filter 'shout': use default", template="{name|shout}")
    assert CaptionSpec(template="{name|trim|short}").template == "{name|trim|short}"


def test_the_functions_of_a_card_that_the_editor_provides_must_exist() -> None:
    _refused(UiSpec, r"unknown size function 'nothing'", size_fn="nothing")
    _refused(UiSpec, r"unknown function 'nothing'", group_used_fn="nothing")
    assert UiSpec(size_fn="switch_size", group_used_fn="switch_group_used").size_fn == "switch_size"


def test_an_effect_names_a_setting_or_a_flag_and_each_with_what_it_needs() -> None:
    _refused(
        EffectSpec,
        r"name either setting or flag, not both",
        default="read",
        setting="m",
        reading=["a"],
        flag="f",
        flag_true="read",
    )
    _refused(EffectSpec, r"setting and reading belong together", default="read", setting="m")
    _refused(EffectSpec, r"setting and reading belong together", default="read", reading=["a"])
    _refused(EffectSpec, r"flag and flag_true belong together", default="write", flag="f")
    _refused(EffectSpec, r"flag and flag_true belong together", default="write", flag_true="read")
    assert EffectSpec(default="write", setting="m", reading=["a"]).reading == ["a"]
    assert EffectSpec(default="write", flag="f", flag_true="read").flag_true == "read"


# ── the shared snippets ──────────────────────────────────────────────


def test_a_folder_without_shared_snippets_has_none_and_one_with_them_gives_them_by_name(
    tmp_path: Path,
) -> None:
    assert manifest.load_shared(tmp_path) == {}
    (tmp_path / "_shared.yaml").write_text(
        "settings:\n  timeout:\n    key: timeout\n    label: Timeout\n    type: integer\n",
        encoding="utf-8",
    )
    assert manifest.load_shared(tmp_path) == {
        "timeout": {"key": "timeout", "label": "Timeout", "type": "integer"}
    }
    (tmp_path / "_shared.yaml").write_text("", encoding="utf-8")
    assert manifest.load_shared(tmp_path) == {}
