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
    NodeManifest,
    PortSpec,
    SettingSpec,
    ShownWhen,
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


# ── a setting that is drawn under a condition ────────────────────────


def test_a_condition_may_hold_a_list_of_more_that_must_all_hold_and_a_null_for_not_set() -> None:
    when = ShownWhen.model_validate(
        {
            "setting": "operator",
            "values": ["Get", None],
            "and": [
                {"setting": "object", "values": ["Body"]},
                {"setting": "which", "values": [None]},
            ],
        }
    )
    assert when.values == ["Get", None]
    assert [(c.setting, c.values) for c in when.also] == [("object", ["Body"]), ("which", [None])]
    # unchanged: the plain form has no list
    assert ShownWhen.model_validate({"setting": "a", "values": ["x"]}).also == []


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"setting": "a", "values": []}, r"values"),
        ({"setting": "a", "values": ["x"], "and": []}, r"and"),
        ({"setting": "a", "values": ["x"], "and": [{"setting": "b", "values": []}]}, r"values"),
        ({"setting": "a", "values": ["x"], "and": [{"setting": "b"}]}, r"values"),
        (
            {
                "setting": "a",
                "values": ["x"],
                "and": [{"setting": "b", "values": ["y"], "and": []}],
            },
            r"and",
        ),
        ({"setting": "a", "values": ["x"], "or": []}, r"or"),
    ],
)
def test_a_condition_that_is_empty_or_names_what_it_may_not_is_refused(
    fields: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ShownWhen.model_validate(fields)


def test_a_condition_may_say_that_the_other_setting_is_set_and_reaches_the_editor_as_written() -> (
    None
):
    """ADR-153, update 2026-12-13: ``{setting, set: true}`` instead of ``values``, as the top condition and in the list ``and``."""
    when = ShownWhen.model_validate({"setting": "branch", "set": True})
    assert (when.setting, when.set, when.values) == ("branch", True, None)
    both = ShownWhen.model_validate(
        {"setting": "mode", "values": ["a"], "and": [{"setting": "branch", "set": True}]}
    )
    assert [(c.setting, c.set, c.values) for c in both.also] == [("branch", True, None)]
    # unchanged: a condition with values is not "set"
    assert ShownWhen.model_validate({"setting": "a", "values": ["x"]}).set is None
    mode = {"key": "mode", "label": "Mode", "type": "select", "options": ["a", "b"]}
    branch = {"key": "branch", "label": "Branch", "type": "text"}
    spec = NodeManifest.model_validate(
        _kind(
            mode,
            branch,
            {**branch, "key": "alone", "shown_when": {"setting": "branch", "set": True}},
            {
                **branch,
                "key": "with_more",
                "shown_when": {
                    "setting": "mode",
                    "values": ["a"],
                    "and": [{"setting": "branch", "set": True}],
                },
            },
            {
                **branch,
                "key": "first_set",
                "shown_when": {
                    "setting": "branch",
                    "set": True,
                    "and": [{"setting": "mode", "values": ["b"]}],
                },
            },
        )
    )
    alone, with_more, first_set = manifest.expand_settings(spec.settings, {})[2:]
    # the editor and the node reference read the key as written, with no empty ``values`` beside it
    assert alone["shown_when"] == {"setting": "branch", "set": True}
    assert with_more["shown_when"] == {
        "setting": "mode",
        "values": ["a"],
        "and": [{"setting": "branch", "set": True}],
    }
    assert first_set["shown_when"] == {
        "setting": "branch",
        "set": True,
        "and": [{"setting": "mode", "values": ["b"]}],
    }


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"setting": "a", "values": ["x"], "set": True}, r"values or set, not both"),
        ({"setting": "a"}, r"values or set"),
        ({"setting": "a", "set": False}, r"set is true.*values: \[null\]"),
        (
            {
                "setting": "a",
                "values": ["x"],
                "and": [{"setting": "b", "values": ["y"], "set": True}],
            },
            r"values or set, not both",
        ),
        (
            {"setting": "a", "values": ["x"], "and": [{"setting": "b", "set": False}]},
            r"set is true",
        ),
        ({"setting": "a", "set": True, "and": []}, r"and"),
        ({"setting": "a", "set": "yes"}, r"valid boolean"),  # a text is no switch
    ],
)
def test_a_condition_names_values_or_set_never_both_and_set_is_only_true(
    fields: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ShownWhen.model_validate(fields)


def test_a_set_condition_names_a_setting_of_the_kind_as_a_values_condition_does() -> None:
    branch = {"key": "branch", "label": "Branch", "type": "text"}
    missing = {"key": "missing", "label": "Missing", "type": "text"}
    NodeManifest.model_validate(
        _kind(branch, {**missing, "shown_when": {"setting": "branch", "set": True}})
    )
    with pytest.raises(ValidationError, match=r"'missing' is shown when 'nothing'"):
        NodeManifest.model_validate(
            _kind(branch, {**missing, "shown_when": {"setting": "nothing", "set": True}})
        )
    with pytest.raises(ValidationError, match=r"'missing' is shown when 'nothing'"):
        NodeManifest.model_validate(
            _kind(
                branch,
                {
                    **missing,
                    "shown_when": {
                        "setting": "branch",
                        "set": True,
                        "and": [{"setting": "nothing", "set": True}],
                    },
                },
            )
        )


def _kind(*settings: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"schema": 1, "kind": "probe", "label": "Probe", "settings": list(settings), **more}


def test_a_condition_names_settings_of_the_kind_and_the_message_names_the_one_that_is_not() -> None:
    mode = {"key": "mode", "label": "Mode", "type": "select", "options": ["a", "b"]}
    other = {"key": "other", "label": "Other", "type": "text"}
    NodeManifest.model_validate(
        _kind(
            mode,
            {
                **other,
                "shown_when": {
                    "setting": "mode",
                    "values": ["a"],
                    "and": [{"setting": "mode", "values": ["b"]}],
                },
            },
        )
    )
    with pytest.raises(ValidationError, match=r"'other' is shown when 'nothing'"):
        NodeManifest.model_validate(
            _kind(mode, {**other, "shown_when": {"setting": "nothing", "values": ["a"]}})
        )
    with pytest.raises(ValidationError, match=r"'other' is shown when 'nothing'"):
        NodeManifest.model_validate(
            _kind(
                mode,
                {
                    **other,
                    "shown_when": {
                        "setting": "mode",
                        "values": ["a"],
                        "and": [{"setting": "nothing", "values": ["x"]}],
                    },
                },
            )
        )


def test_the_list_of_more_conditions_reaches_the_editor_as_the_key_and() -> None:
    spec = NodeManifest.model_validate(
        _kind(
            {"key": "mode", "label": "Mode", "type": "select", "options": ["a", "b"]},
            {
                "key": "other",
                "label": "Other",
                "type": "text",
                "shown_when": {
                    "setting": "mode",
                    "values": ["a", None],
                    "and": [{"setting": "mode", "values": ["b"]}],
                },
            },
        )
    )
    (_, other) = manifest.expand_settings(spec.settings, {})
    assert other["shown_when"] == {
        "setting": "mode",
        "values": ["a", None],
        "and": [{"setting": "mode", "values": ["b"]}],
    }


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
    assert EffectSpec(default="write", setting="m", reading=["a"]).when_unset is None
    assert EffectSpec(default="write", flag="f", flag_true="read").flag_true == "read"


def test_an_effect_may_name_a_second_setting_that_decides_while_the_first_has_no_value() -> None:
    fallback = {"setting": "n", "reading": ["x"]}
    spec = EffectSpec(
        default="write",
        setting="m",
        reading=["a"],
        when_unset=fallback,  # type: ignore[arg-type]  # the part as a manifest hands it, a mapping the model validates
    )
    assert spec.when_unset is not None
    assert (spec.when_unset.setting, spec.when_unset.reading) == ("n", ["x"])
    _refused(EffectSpec, r"when_unset needs setting", default="write", when_unset=fallback)
    _refused(
        EffectSpec,
        r"when_unset needs setting",
        default="write",
        flag="f",
        flag_true="read",
        when_unset=fallback,
    )
    _refused(
        EffectSpec,
        r"reading",
        default="write",
        setting="m",
        reading=["a"],
        when_unset={"setting": "n", "reading": []},
    )
    _refused(
        EffectSpec,
        r"must name another setting",
        default="write",
        setting="m",
        reading=["a"],
        when_unset={"setting": "m", "reading": ["a"]},
    )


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
