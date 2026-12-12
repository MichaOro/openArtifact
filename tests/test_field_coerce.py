"""What a text stands for in the type of a field (an input given as text, an output built from references), what the editor is told about the
types, and the one document that cannot be stored (ADR-083)."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.graph import field_schema as schema


def _field(kind: str, **extra: Any) -> dict[str, Any]:
    return {"name": "f", "type": kind, "required": True, **extra}


@pytest.mark.parametrize(
    ("field", "text", "expected"),
    [
        (_field("text"), "  as written ", "  as written "),
        (_field("number"), " 42 ", 42),
        (_field("number"), "2.50", 2.5),
        (_field("number"), "3.0", 3),
        (_field("boolean"), " TRUE ", True),
        (_field("boolean"), "false", False),
        (_field("choice", choices=["a", "b"]), "b", "b"),
        (_field("list"), '["x", "y"]', ["x", "y"]),
        (_field("list"), "one\n\n two \n", ["one", " two "]),
        (_field("list"), "", []),
    ],
)
def test_a_text_becomes_the_value_its_field_holds(
    field: dict[str, Any], text: str, expected: Any
) -> None:
    value = schema.coerce(field, text)
    assert value == expected and type(value) is type(expected)


@pytest.mark.parametrize(
    ("field", "text", "message"),
    [
        (
            _field("text"),
            "x" * (schema.MAX_TEXT_CHARS + 1),
            # a content text names the setting that holds its length (ADR-178 addendum 3)
            rf"^'f' is longer than {schema.MAX_TEXT_CHARS} characters \(the content length, Settings > Personal > Execution, Content length\)$",
        ),
        (_field("number"), "twelve", r"^'f' must be a number, not 'twelve'$"),
        (_field("number"), "x" * 100, rf"^'f' must be a number, not '{'x' * 40}'$"),
        (_field("number"), "nan", r"^'f' must be a finite number$"),
        (_field("number"), "inf", r"^'f' must be a finite number$"),
        (_field("number"), "-inf", r"^'f' must be a finite number$"),
        (_field("boolean"), "yes", r"^'f' must be true or false, not 'yes'$"),
        (_field("choice", choices=["a", "b"]), "c", r"^'f' must be one of: a, b$"),
        (_field("list"), "[1, 2", r"^'f' must be a list of texts$"),
        (_field("list"), "[1, 2]", r"^'f' must be a list of texts$"),
        (
            _field("list"),
            "\n".join("x" for _ in range(schema.MAX_LIST_ITEMS + 1)),
            rf"^'f' has more than {schema.MAX_LIST_ITEMS} entries$",
        ),
        (
            _field("list"),
            "y" * (schema.MAX_ITEM_CHARS + 1),
            rf"^'f' has an entry longer than {schema.MAX_ITEM_CHARS} characters$",
        ),
    ],
)
def test_a_text_that_does_not_fit_its_field_says_in_plain_words_why(
    field: dict[str, Any], text: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        schema.coerce(field, text)


def test_the_editor_is_told_the_types_and_bounds_and_an_output_is_never_required() -> None:
    plain = schema.describe()
    assert plain["field_required"] is True and "field_extra" not in plain
    assert [t for t in plain["field_types"] if t == "choice"] == ["choice"]
    assert plain["max_fields"] == schema.MAX_FIELDS
    assert plain["field_limits"]["choices"] == [2, schema.MAX_CHOICES]
    output = schema.describe("value")
    assert output["field_extra"] == "value" and output["field_required"] is False
    assert (
        "choice" not in output["field_types"]
    )  # an output built from references cannot be a choice
    assert "choice" in schema.describe("default")["field_types"]


def test_a_document_with_a_lone_surrogate_cannot_be_stored_and_says_so() -> None:
    fields = [_field("text")]
    assert schema.validate(fields, {"f": "\ud800"}) == ["the document cannot be stored as JSON"]


def test_an_input_or_output_text_may_be_as_long_as_every_other_text_of_the_application() -> None:
    for length in (20_000, 100_000):
        assert schema.coerce(_field("text"), "x" * length) == "x" * length
    with pytest.raises(
        ValueError,
        match=r"^'f' is longer than 100000 characters \(the content length, Settings > Personal > Execution, Content length\)$",
    ):
        schema.coerce(_field("text"), "x" * 100_001)


def test_the_editor_is_told_how_long_a_default_and_a_value_may_be() -> None:
    assert schema.describe("default")["field_limits"]["extra_chars"] == 100_000
    assert schema.describe("value")["field_limits"]["extra_chars"] == 100_000
