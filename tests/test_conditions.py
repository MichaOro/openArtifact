"""The comparison module (card #449): typed operators, the condition tree, limits and the per-condition result."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.engine.conditions import (
    MAX_CONDITIONS,
    MAX_DEPTH,
    MAX_JSON_DEPTH,
    MAX_JSON_LENGTH,
    MAX_VALUE_LENGTH,
    SHOWN_CHARS,
    Condition,
    ConditionTreeError,
    ValueConversionError,
    evaluate_condition,
    evaluate_tree,
    operators_by_type,
    parse_tree,
)


def cond(value_type: str, operator: str, left: str, right: str = "") -> dict[str, Any]:
    return {
        "type": "condition",
        "value_type": value_type,
        "operator": operator,
        "left": left,
        "right": right,
    }


def group(mode: str, *items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "group", "mode": mode, "items": list(items)}


def holds(
    value_type: str,
    operator: str,
    left: str,
    right: str = "",
    *,
    decimal: str = ".",
    case_sensitive: bool = True,
) -> bool:
    tree = parse_tree(group("all", cond(value_type, operator, left, right)))
    result = evaluate_tree(tree, decimal_separator=decimal, case_sensitive=case_sensitive)
    assert result.passed is not None, result.conditions[0].error
    return result.passed


def refuses(
    value_type: str, operator: str, left: str, right: str, reason: str, *, decimal: str = "."
) -> None:
    tree = parse_tree(group("all", cond(value_type, operator, left, right)))
    item = tree.items[0]
    assert isinstance(item, Condition)
    with pytest.raises(ValueConversionError, match=reason):
        evaluate_condition(item, decimal_separator=decimal)


# --- the operator list -----------------------------------------------------------------------------------------


def test_operator_list_per_type() -> None:
    table = operators_by_type()
    assert list(table) == ["string", "number", "boolean", "datetime", "array", "object"]
    assert [o.name for o in table["string"]] == [
        "equals", "not equals", "contains", "not contains", "starts with", "ends with", "is empty", "is not empty",
    ]  # fmt: skip
    assert [o.name for o in table["number"]] == [
        "=",
        "!=",
        ">",
        "<",
        ">=",
        "<=",
        "is empty",
        "is not empty",
    ]
    assert [o.label for o in table["number"]][:6] == ["=", "≠", ">", "<", "≥", "≤"]
    assert [o.name for o in table["boolean"]] == ["is true", "is false", "is empty", "is not empty"]
    assert [o.name for o in table["datetime"]] == [
        "is equal to", "is before", "is after", "is before or equal", "is after or equal", "is empty", "is not empty",
    ]  # fmt: skip
    assert [o.name for o in table["array"]] == [
        "contains", "not contains", "length equals", "length greater than", "length less than", "is empty", "is not empty",
    ]  # fmt: skip
    assert [o.name for o in table["object"]] == [
        "has key", "does not have key", "is empty", "is not empty",
    ]  # fmt: skip


def test_unary_operators_are_marked() -> None:
    unary = {(t, o.name) for t, ops in operators_by_type().items() for o in ops if o.unary}
    emptiness = {
        (t, n)
        for t in ("string", "number", "boolean", "datetime", "array", "object")
        for n in ("is empty", "is not empty")
    }
    assert unary == emptiness | {("boolean", "is true"), ("boolean", "is false")}


# --- strings ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "left", "right", "case_sensitive", "expected"),
    [
        ("equals", "abc", "abc", True, True),
        ("equals", "  abc ", "abc", True, True),
        ("equals", "ABC", "abc", True, False),
        ("equals", "ABC", "abc", False, True),
        ("equals", "5", "5.0", True, False),
        ("not equals", "a", "b", True, True),
        ("not equals", "A", "a", False, False),
        ("contains", "hello world", "o w", True, True),
        ("contains", "hello", "HELL", True, False),
        ("contains", "hello", "HELL", False, True),
        ("not contains", "hello", "xyz", True, True),
        ("not contains", "hello", "ell", True, False),
        ("starts with", "hello", "he", True, True),
        ("starts with", "hello", "lo", True, False),
        ("ends with", "hello", "lo", True, True),
        ("ends with", "Hello", "LO", False, True),
        ("is empty", "", "", True, True),
        ("is empty", "   \n", "", True, True),
        ("is empty", "null", "", True, False),
        ("is empty", "[]", "", True, False),
        ("is not empty", "x", "", True, True),
        ("is not empty", "  ", "", True, False),
    ],
)
def test_string_operators(
    operator: str, left: str, right: str, case_sensitive: bool, expected: bool
) -> None:
    assert holds("string", operator, left, right, case_sensitive=case_sensitive) is expected


# --- numbers ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        ("=", "1e3", "1000", True),
        ("=", "1E3", "1000.0", True),
        ("=", "1.50", "1.5", True),
        ("=", ".5", "0.5", True),
        ("=", "5.", "5", True),
        ("=", "+7", "7", True),
        ("=", "0.1", "0.10000000000000001", False),  # Decimal, not float
        ("!=", "1", "2", True),
        ("!=", "2.0", "2", False),
        (">", "10", "9", True),
        (">", "-1", "-2", True),
        (">", "2", "2", False),
        ("<", "9", "10", True),
        ("<", "1e-3", "0.01", True),
        (">=", "2", "2", True),
        (">=", "1", "2", False),
        ("<=", "2", "2.00", True),
        ("<=", "3", "2", False),
        ("is empty", "", "", True),
        ("is empty", " ", "", True),
        ("is empty", "0", "", False),
        ("is not empty", "0", "", True),
        ("is not empty", "", "", False),
    ],
)
def test_number_operators_with_point(operator: str, left: str, right: str, expected: bool) -> None:
    assert holds("number", operator, left, right) is expected


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        ("=", "1,5", "1,50", True),
        (">", "1,5", "1,25", True),
        ("=", "1,5e2", "150", True),
        ("=", ",5", "0,5", True),
        ("<", "-0,1", "0", True),
    ],
)
def test_number_operators_with_comma(operator: str, left: str, right: str, expected: bool) -> None:
    assert holds("number", operator, left, right, decimal=",") is expected


def test_number_with_the_other_separator_is_an_error() -> None:
    refuses(
        "number", "=", "1,5", "1.5", "left value '1,5' contains ','; the decimal separator is '.'"
    )
    refuses(
        "number",
        ">",
        "1.5",
        "1,5",
        "left value '1.5' contains '.'; the decimal separator is ','",
        decimal=",",
    )
    refuses(
        "number",
        ">",
        "2",
        "1,000.5",
        "right value '1,000.5' contains ','; the decimal separator is '.'",
    )


@pytest.mark.parametrize(
    ("left", "reason"),
    [
        ("abc", "'abc' is not a number"),
        ("", "an empty value is not a number"),
        ("1 000", "'1 000' is not a number"),
        ("1.2.3", "'1.2.3' is not a number"),
        ("0x10", "'0x10' is not a number"),
        ("NaN", "'NaN' is not a number"),
        ("1e", "'1e' is not a number"),
    ],
)
def test_number_that_cannot_be_read_is_an_error(left: str, reason: str) -> None:
    refuses("number", "=", left, "1", reason)


def test_number_error_names_the_side() -> None:
    refuses("number", "<", "1", "x", "right value 'x' is not a number")
    refuses("number", "<", "y", "1", "left value 'y' is not a number")


# --- booleans --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "left", "expected"),
    [
        ("is true", "true", True),
        ("is true", "TRUE", True),
        ("is true", " True ", True),
        ("is true", "false", False),
        ("is false", "False", True),
        ("is false", "true", False),
        ("is empty", "", True),
        ("is empty", "  ", True),
        ("is empty", "false", False),
        ("is not empty", "false", True),
        ("is not empty", "", False),
    ],
)
def test_boolean_operators(operator: str, left: str, expected: bool) -> None:
    assert holds("boolean", operator, left) is expected


@pytest.mark.parametrize("left", ["yes", "1", "", "null", "truee"])
def test_boolean_other_than_true_false_is_an_error(left: str) -> None:
    refuses("boolean", "is true", left, "", "is not true or false")


# --- date and time ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        ("is equal to", "2026-03-01", "2026-03-01T00:00:00", True),
        ("is equal to", "2026-03-01 10:00:00", "2026-03-01T10:00:00.000", True),
        ("is equal to", "2026-03-01T10:00", "2026-03-01T10:00:00", True),
        ("is equal to", "2026-03-01", "2026-03-01T00:00:01", False),
        ("is before", "2026-03-01", "2026-03-02", True),
        ("is before", "2026-03-01", "2026-03-01", False),
        ("is after", "2026-03-01T10:00:00.5", "2026-03-01T10:00:00", True),
        ("is after", "2026-03-01", "2026-03-01", False),
        ("is before or equal", "2026-03-01", "2026-03-01", True),
        ("is before or equal", "2026-03-02", "2026-03-01", False),
        ("is after or equal", "2026-03-01T00:00:00", "2026-03-01", True),
        ("is after or equal", "2026-02-28", "2026-03-01", False),
        ("is empty", "", "", True),
        ("is empty", "2026-03-01", "", False),
        ("is not empty", "2026-03-01", "", True),
        ("is not empty", " ", "", False),
    ],
)
def test_datetime_operators(operator: str, left: str, right: str, expected: bool) -> None:
    assert holds("datetime", operator, left, right) is expected


def test_zone_is_read_but_not_converted() -> None:
    # 10:00+02:00 is 08:00 UTC, yet the wall clock counts: it is later than 09:00Z, not earlier.
    assert (
        holds("datetime", "is after", "2026-03-01T10:00:00+02:00", "2026-03-01T09:00:00Z") is True
    )
    assert (
        holds("datetime", "is equal to", "2026-03-01T10:00:00+02:00", "2026-03-01T10:00:00Z")
        is True
    )
    assert (
        holds("datetime", "is equal to", "2026-03-01T10:00:00-05:30", "2026-03-01T10:00:00") is True
    )
    assert (
        holds("datetime", "is before", "2026-03-01T10:00:00Z", "2026-03-01T10:00:01+09:00") is True
    )


def test_epoch_is_seconds_read_as_utc_wall_clock() -> None:
    assert holds("datetime", "is equal to", "0", "1970-01-01") is True
    assert holds("datetime", "is equal to", "1767225600", "2026-01-01T00:00:00") is True
    assert holds("datetime", "is after", "1767225601", "2026-01-01T00:00:00Z") is True
    assert holds("datetime", "is before", "-1", "1970-01-01") is True


def test_epoch_milliseconds_is_an_error_with_a_hint() -> None:
    refuses(
        "datetime",
        "is equal to",
        "1767225600000",
        "2026-01-01",
        "looks like milliseconds; only seconds are read",
    )
    refuses(
        "datetime",
        "is equal to",
        "2026-01-01",
        "1767225600000",
        "right value .* looks like milliseconds",
    )


@pytest.mark.parametrize(
    ("left", "reason"),
    [
        ("garbage", "'garbage' is not a date or time"),
        ("", "an empty value is not a date or time"),
        ("2026-02-30", "'2026-02-30' is not a valid date"),
        ("2026-13-01", "'2026-13-01' is not a valid date"),
        ("2026-03-01T24:00:00", "'2026-03-01T24:00:00' is not a valid time"),
        ("2026-03-01T10:61:00", "'2026-03-01T10:61:00' is not a valid time"),
        ("2026-03-01T10:00:00+25:00", "'2026-03-01T10:00:00\\+25:00' is not a valid time zone"),
        ("2026-03-01Z", "'2026-03-01Z' is not a date or time"),
        ("01.03.2026", "'01.03.2026' is not a date or time"),
    ],
)
def test_datetime_that_cannot_be_read_is_an_error(left: str, reason: str) -> None:
    refuses("datetime", "is before", left, "2026-03-01", reason)


# --- parsing and checking the tree -----------------------------------------------------------------------------


def test_parse_builds_the_model() -> None:
    tree = parse_tree(
        group(
            "any", cond("string", "equals", "a", "b"), group("all", cond("number", ">", "2", "1"))
        )
    )
    assert tree.mode == "any"
    assert len(tree.items) == 2
    first, second = tree.items
    assert isinstance(first, Condition)
    assert (first.value_type, first.operator, first.left, first.right) == (
        "string",
        "equals",
        "a",
        "b",
    )
    assert not isinstance(second, Condition)
    assert second.mode == "all"


def test_missing_left_and_right_default_to_empty() -> None:
    tree = parse_tree(
        group("all", {"type": "condition", "value_type": "string", "operator": "is empty"})
    )
    item = tree.items[0]
    assert isinstance(item, Condition)
    assert (item.left, item.right) == ("", "")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (None, r"^tree: expected an object, got NoneType"),
        ([], r"^tree: expected an object, got list"),
        (
            {"type": "condition", "value_type": "string", "operator": "equals"},
            r"^tree: the top level must be a group",
        ),
        ({"mode": "all", "items": []}, r"^tree: 'type' must be 'group' or 'condition'"),
        ({"type": "group", "mode": "all", "items": []}, r"^tree: the group has no condition"),
        ({"type": "group", "mode": "all"}, r"^tree: 'items' must be a list"),
        (
            {"type": "group", "mode": "none", "items": [1]},
            r"^tree: 'mode' must be 'all' or 'any', got 'none'",
        ),
        ({"type": "group", "mode": "all", "items": [], "x": 1}, r"^tree: unknown key 'x'"),
    ],
)
def test_parse_refuses_a_malformed_root(raw: Any, message: str) -> None:
    with pytest.raises(ConditionTreeError, match=message):
        parse_tree(raw)


def test_error_names_the_path_of_the_item() -> None:
    tree = group(
        "all",
        cond("string", "equals", "a", "a"),
        cond("string", "equals", "a", "a"),
        group("any", cond("number", "contains", "1", "1")),
    )
    with pytest.raises(
        ConditionTreeError,
        match=r"^items\[2\]\.items\[0\]: operator 'contains' does not belong to type 'number'",
    ) as caught:
        parse_tree(tree)
    assert caught.value.path == "items[2].items[0]"


def test_error_lists_the_allowed_operators() -> None:
    with pytest.raises(
        ConditionTreeError, match=r"allowed: is true, is false, is empty, is not empty"
    ):
        parse_tree(group("all", cond("boolean", "equals", "a")))


def test_unknown_value_type_and_missing_fields() -> None:
    with pytest.raises(
        ConditionTreeError,
        match=r"^items\[0\]: 'value_type' must be one of string, number, boolean, datetime, array, object, got 'table'",
    ):
        parse_tree(group("all", cond("table", "equals", "a")))
    with pytest.raises(ConditionTreeError, match=r"^items\[0\]: 'operator' is missing"):
        parse_tree(group("all", {"type": "condition", "value_type": "string"}))
    with pytest.raises(ConditionTreeError, match=r"^items\[1\]: 'left' must be text, got int"):
        parse_tree(
            group(
                "all", cond("string", "equals", "a"), {**cond("string", "equals", "a"), "left": 5}
            )
        )
    with pytest.raises(ConditionTreeError, match=r"^items\[0\]: unknown key 'case'"):
        parse_tree(group("all", {**cond("string", "equals", "a"), "case": True}))


def test_empty_nested_group_is_an_error_with_its_path() -> None:
    with pytest.raises(
        ConditionTreeError, match=r"^items\[1\]\.items\[0\]: the group has no condition"
    ):
        parse_tree(group("all", cond("string", "equals", "a"), group("any", group("all"))))


def nested(levels: int) -> dict[str, Any]:
    """A chain of ``levels`` groups, the innermost holding one condition."""
    inner: dict[str, Any] = group("all", cond("string", "equals", "a", "a"))
    for _ in range(levels - 1):
        inner = group("all", inner)
    return inner


def test_depth_ten_is_allowed_and_eleven_is_refused() -> None:
    assert MAX_DEPTH == 10
    parse_tree(nested(10))
    with pytest.raises(
        ConditionTreeError, match=r"groups are nested too deep \(more than 10 levels\)"
    ) as caught:
        parse_tree(nested(11))
    assert caught.value.path == ".".join(["items[0]"] * 10)
    assert str(caught.value).startswith(caught.value.path + ": ")


def test_two_hundred_conditions_are_allowed_and_two_hundred_one_refused() -> None:
    assert MAX_CONDITIONS == 200
    parse_tree(group("all", *[cond("string", "equals", "a", "a") for _ in range(200)]))
    with pytest.raises(ConditionTreeError, match=r"^items\[200\]: more than 200 conditions"):
        parse_tree(group("all", *[cond("string", "equals", "a", "a") for _ in range(201)]))


def test_conditions_are_counted_across_groups() -> None:
    part = [cond("string", "equals", "a", "a") for _ in range(100)]
    with pytest.raises(
        ConditionTreeError, match=r"^items\[2\]\.items\[0\]: more than 200 conditions"
    ):
        parse_tree(group("all", group("any", *part), group("any", *part), group("any", *part)))


def test_value_length_limit() -> None:
    assert MAX_VALUE_LENGTH == 500
    parse_tree(group("all", cond("string", "equals", "x" * 500, "y" * 500)))
    with pytest.raises(
        ConditionTreeError, match=r"^items\[0\]: 'left' is longer than 500 characters \(501\)"
    ):
        parse_tree(group("all", cond("string", "equals", "x" * 501)))
    with pytest.raises(
        ConditionTreeError, match=r"^items\[0\]: 'right' is longer than 500 characters \(501\)"
    ):
        parse_tree(group("all", cond("string", "equals", "x", "y" * 501)))


# --- evaluating the tree ---------------------------------------------------------------------------------------


def test_all_needs_every_condition_any_needs_one() -> None:
    items = (cond("string", "equals", "a", "a"), cond("string", "equals", "a", "b"))
    assert evaluate_tree(parse_tree(group("all", *items))).passed is False
    assert evaluate_tree(parse_tree(group("any", *items))).passed is True
    assert evaluate_tree(parse_tree(group("any", items[1]))).passed is False
    assert evaluate_tree(parse_tree(group("all", items[0]))).passed is True


def test_nested_groups() -> None:
    yes, no = cond("string", "equals", "a", "a"), cond("string", "equals", "a", "b")
    assert evaluate_tree(parse_tree(group("all", yes, group("any", no, yes)))).passed is True
    assert (
        evaluate_tree(parse_tree(group("all", yes, group("any", no, group("all", yes, no))))).passed
        is False
    )
    assert (
        evaluate_tree(parse_tree(group("any", no, group("all", yes, group("any", no, yes))))).passed
        is True
    )


def test_result_lists_every_condition_with_its_path() -> None:
    tree = parse_tree(
        group(
            "any",
            cond("number", ">", "3", "2"),
            group(
                "all", cond("string", "contains", "abc", "z"), cond("boolean", "is true", "TRUE")
            ),
        )
    )
    result = evaluate_tree(tree)
    assert result.passed is True
    assert [(c.path, c.value_type, c.operator, c.result, c.error) for c in result.conditions] == [
        ("items[0]", "number", ">", True, None),
        (
            "items[1].items[0]",
            "string",
            "contains",
            False,
            None,
        ),  # no short circuit: the trace is complete
        ("items[1].items[1]", "boolean", "is true", True, None),
    ]
    assert (result.conditions[0].left, result.conditions[0].right) == ("3", "2")


def test_unconvertible_value_is_an_error_not_false() -> None:
    tree = parse_tree(
        group(
            "any",
            cond("number", ">", "abc", "2"),
            cond("string", "equals", "a", "a"),
            cond("boolean", "is true", "x"),
        )
    )
    result = evaluate_tree(tree)
    assert result.passed is None  # not decided, although the second condition holds
    assert [(c.result, c.error) for c in result.conditions] == [
        (None, "left value 'abc' is not a number"),
        (True, None),
        (None, "'x' is not true or false"),
    ]
    assert result.error == "items[0]: left value 'abc' is not a number"


def test_decimal_separator_and_case_are_parameters_of_the_call() -> None:
    tree = parse_tree(
        group("all", cond("number", "=", "1,5", "1,5"), cond("string", "equals", "A", "a"))
    )
    assert evaluate_tree(tree, decimal_separator=",", case_sensitive=False).passed is True
    assert evaluate_tree(tree, decimal_separator=",", case_sensitive=True).passed is False
    assert evaluate_tree(tree, decimal_separator=",").conditions[0].error is None
    assert (
        evaluate_tree(tree).conditions[0].error
        == "left value '1,5' contains ','; the decimal separator is '.'"
    )


def test_unknown_decimal_separator_is_refused() -> None:
    tree = parse_tree(group("all", cond("string", "equals", "a", "a")))
    with pytest.raises(ValueError, match=r"decimal_separator must be '\.' or ','"):
        evaluate_tree(tree, decimal_separator=";")


def test_shown_values_are_shortened() -> None:
    assert SHOWN_CHARS == 200
    tree = parse_tree(group("all", cond("string", "contains", "x" * 400, "x")))
    assert evaluate_tree(tree).conditions[0].left == "x" * 200 + "…"


def test_to_data_for_the_trace() -> None:
    tree = parse_tree(group("all", cond("number", "<", "1", "2"), cond("string", "is empty", " ")))
    assert evaluate_tree(tree).to_data() == {
        "condition": True,
        "conditions": [
            {
                "path": "items[0]",
                "type": "number",
                "operator": "<",
                "left": "1",
                "right": "2",
                "result": True,
                "error": None,
            },
            {
                "path": "items[1]",
                "type": "string",
                "operator": "is empty",
                "left": "",
                "right": "",
                "result": True,
                "error": None,
            },
        ],
    }


# --- arrays and objects: JSON text -----------------------------------------------------------------------------


def refuses_text(value_type: str, operator: str, left: str, right: str, reason: str) -> None:
    """Like ``refuses`` but on the resolved texts, which may be longer than a text of the tree is allowed to be."""
    with pytest.raises(ValueConversionError, match=reason):
        evaluate_condition(Condition(value_type, operator, left, right))


def brackets(levels: int, inner: str = "1") -> str:
    return "[" * levels + inner + "]" * levels


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        # the right side is read as JSON first ...
        ("contains", "[1, 2, 3]", "2", True),
        ("contains", "[1, 2, 3]", "4", False),
        ("contains", "[1, 2.5]", "2.5", True),
        ("contains", "[1.0]", "1", True),  # numbers are compared as numbers
        ("contains", '["a", "b"]', '"a"', True),
        ("contains", '["1", "2"]', "1", False),  # 1 is the JSON number, not the text "1"
        ("contains", '["1", "2"]', '"1"', True),
        ("contains", "[true, null]", "true", True),
        ("contains", "[1]", "true", False),  # true is not 1
        ("contains", "[true]", "1", False),
        ("contains", "[null]", "null", True),
        ("contains", "[1, null]", "null", True),
        ("contains", "[[1, 2], [3]]", "[1, 2]", True),
        ("contains", "[[1, 2], [3]]", "[2, 1]", False),
        ("contains", '[{"a": 1, "b": 2}]', '{"b": 2, "a": 1}', True),
        ("contains", '[{"a": 1}]', '{"a": 2}', False),
        # ... and when it is not JSON, as the text it is
        ("contains", '["red", "green"]', "red", True),
        ("contains", '["red", "green"]', "blue", False),
        ("contains", '["red green"]', "red green", True),
        ("contains", '["red"]', "re", False),  # an element, not a part of one
        ("contains", "[]", "x", False),
        ("contains", '[""]', "", True),  # an empty right side is the empty text
        ("contains", "[1]", "", False),
        ("not contains", "[1, 2, 3]", "4", True),
        ("not contains", "[1, 2, 3]", "3", False),
        ("not contains", '["a"]', "b", True),
        ("length equals", "[1, 2, 3]", "3", True),
        ("length equals", "[]", "0", True),
        ("length equals", "[1, 2]", "3", False),
        ("length equals", "[1, 2]", " +2 ", True),
        ("length greater than", "[1, 2, 3]", "2", True),
        ("length greater than", "[1, 2, 3]", "3", False),
        ("length greater than", "[]", "-1", True),
        ("length less than", "[1, 2, 3]", "4", True),
        ("length less than", "[1, 2, 3]", "3", False),
        ("length less than", "[]", "1", True),
        ("is empty", "[]", "", True),
        ("is empty", " [ ] ", "", True),
        ("is empty", "[null]", "", False),
        ("is empty", "[[]]", "", False),
        ("is not empty", "[0]", "", True),
        ("is not empty", "[]", "", False),
    ],
)
def test_array_operators(operator: str, left: str, right: str, expected: bool) -> None:
    assert holds("array", operator, left, right) is expected


def test_array_elements_that_are_numbers_are_read_exactly() -> None:
    assert holds("array", "contains", "[0.1, 0.2]", "0.1")
    assert holds("array", "contains", "[12345678901234567890123]", "12345678901234567890123")
    assert not holds("array", "contains", "[12345678901234567890123]", "12345678901234567890124")
    assert holds("array", "contains", "[1e2]", "100")


def test_the_case_switch_does_not_touch_array_texts() -> None:
    assert not holds("array", "contains", '["Red"]', "red", case_sensitive=False)


@pytest.mark.parametrize(
    ("operator", "left", "right", "expected"),
    [
        ("has key", '{"a": 1}', "a", True),
        ("has key", '{"a": 1}', "b", False),
        ("has key", '{"a": null}', "a", True),  # a key with null is there
        ("has key", '{"a": {"b": {"c": 0}}}', "a.b.c", True),
        ("has key", '{"a": {"b": {"c": 0}}}', "a.b", True),
        ("has key", '{"a": {"b": 1}}', "a.x", False),
        ("has key", '{"a": 1}', "a.b", False),  # a number has no keys
        ("has key", '{"a": null}', "a.b", False),
        ("has key", '{"a": "text"}', "a.0", False),  # nor has a text
        ("has key", '{"items": [{"id": 7}, {"id": 8}]}', "items.0", True),
        ("has key", '{"items": [{"id": 7}, {"id": 8}]}', "items.1.id", True),
        ("has key", '{"items": [{"id": 7}, {"id": 8}]}', "items.2", False),
        ("has key", '{"items": [{"id": 7}]}', "items.0.name", False),
        ("has key", '{"items": [1]}', "items.-1", False),  # no negative index
        ("has key", '{"items": [1]}', "items.x", False),
        ("has key", '{"items": [1]}', "items.00", False),  # an index is written plainly
        ("has key", '{"0": "zero"}', "0", True),  # a key that looks like an index
        ("has key", '{"a": {"0": 1}}', "a.0", True),
        ("has key", '{"a.b": 1}', "a.b", False),  # a key with a dot cannot be addressed
        ("has key", '{"a.b": 1}', "a", False),
        ("has key", '{"a": 1}', " a ", True),  # the path is trimmed
        ("has key", '{"A": 1}', "a", False),  # case counts
        ("has key", '{"é": 1}', "é", True),
        ("does not have key", '{"a": 1}', "b", True),
        ("does not have key", '{"a": 1}', "a", False),
        ("does not have key", '{"a": {"b": 1}}', "a.b", False),
        ("does not have key", '{"a": {"b": 1}}', "a.c", True),
        ("is empty", "{}", "", True),
        ("is empty", " { } ", "", True),
        ("is empty", '{"a": 1}', "", False),
        ("is not empty", '{"a": 1}', "", True),
        ("is not empty", "{}", "", False),
    ],
)
def test_object_operators(operator: str, left: str, right: str, expected: bool) -> None:
    assert holds("object", operator, left, right) is expected


@pytest.mark.parametrize("operator", ["has key", "does not have key"])
@pytest.mark.parametrize("path", ["", "  ", ".", "a.", ".a", "a..b"])
def test_a_key_path_with_an_empty_part_is_an_error(operator: str, path: str) -> None:
    refuses_text("object", operator, '{"a": 1}', path, "right value .* key path")


@pytest.mark.parametrize(
    ("value_type", "operator", "left", "reason"),
    [
        (
            "array",
            "is empty",
            "",
            r"left value is empty .*not JSON",
        ),  # "" is no JSON, not an empty array
        ("array", "is not empty", "   ", r"left value is empty .*not JSON"),
        ("array", "length equals", "", r"left value is empty .*not JSON"),
        ("object", "is empty", "", r"left value is empty .*not JSON"),
        ("object", "has key", "", r"left value is empty .*not JSON"),
    ],
)
def test_an_empty_text_is_not_json_so_it_is_an_error_even_for_is_empty(
    value_type: str, operator: str, left: str, reason: str
) -> None:
    refuses_text(value_type, operator, left, "1", reason)


@pytest.mark.parametrize("value_type", ["array", "object"])
@pytest.mark.parametrize(
    "left",
    ["not json", "[1, 2", "{'a': 1}", "[1,]", "NaN", "[Infinity]", "{a: 1}", "[1] [2]", "[1]x"],
)
def test_text_that_is_not_json_is_an_error_naming_the_side(value_type: str, left: str) -> None:
    refuses_text(value_type, "is empty", left, "", r"left value '.*' is not valid JSON \(.+\)")


def test_a_syntax_error_names_the_position_and_a_constant_that_is_no_json_names_itself() -> None:
    refuses_text(
        "array", "is empty", "[1, 2", "", r"'\[1, 2' is not valid JSON \(.+ at position 5\)"
    )
    refuses_text("array", "is empty", "[NaN]", "", r"\(NaN is not JSON\)")


@pytest.mark.parametrize(
    ("value_type", "operator", "left", "reason"),
    [
        ("array", "is empty", "null", "is null, not an array"),
        ("array", "is empty", '{"a": 1}', "is an object, not an array"),
        ("array", "is empty", '"text"', "is a string, not an array"),
        ("array", "is empty", "12", "is a number, not an array"),
        ("array", "is empty", "true", "is a boolean, not an array"),
        ("object", "is empty", "null", "is null, not an object"),
        ("object", "has key", "[1]", "is an array, not an object"),
        ("object", "is empty", '"text"', "is a string, not an object"),
        ("object", "is empty", "1.5", "is a number, not an object"),
    ],
)
def test_json_of_the_other_type_is_an_error(
    value_type: str, operator: str, left: str, reason: str
) -> None:
    refuses_text(value_type, operator, left, "a", f"left value {reason}")


@pytest.mark.parametrize("right", ["", "x", "1.5", "1,5", "two", "1e2", "[1]"])
@pytest.mark.parametrize("operator", ["length equals", "length greater than", "length less than"])
def test_a_length_must_be_a_whole_number(operator: str, right: str) -> None:
    refuses_text("array", operator, "[1]", right, "right value .* is not a whole number")


def test_the_decimal_separator_does_not_matter_for_array_texts() -> None:
    assert holds("array", "contains", "[1.5]", "1.5", decimal=",")
    assert holds("array", "length equals", "[1, 2]", "2", decimal=",")


def test_nesting_to_the_limit_is_read_and_beyond_it_is_an_error() -> None:
    assert MAX_JSON_DEPTH == 20
    assert holds("array", "is not empty", brackets(20))
    refuses_text("array", "is empty", brackets(21), "", "nested too deep .*more than 20")
    deep_object = '{"a":' * 21 + "1" + "}" * 21
    refuses_text("object", "is empty", deep_object, "", "nested too deep .*more than 20")
    refuses_text(
        "array", "is empty", brackets(5000), "", "nested too deep"
    )  # no crash of the parser
    refuses_text("array", "contains", "[1]", brackets(21), "right value .*nested too deep")


def test_the_depth_counts_objects_and_arrays_together() -> None:
    assert holds("object", "has key", '{"a":' * 10 + "[" * 10 + "1" + "]" * 10 + "}" * 10, "a")
    refuses_text(
        "object", "has key", '{"a":' * 11 + "[" * 10 + "1" + "]" * 10 + "}" * 11, "a", "too deep"
    )


def test_a_json_text_beyond_the_size_limit_is_an_error_not_read() -> None:
    big = "[" + ",".join(["1"] * (MAX_JSON_LENGTH // 2)) + "]"
    assert len(big) > MAX_JSON_LENGTH
    refuses_text("array", "is empty", big, "", r"left value is longer than \d+ characters")
    refuses_text("array", "contains", "[1]", big, "right value is longer")


def test_an_error_shows_a_cut_text_of_the_value() -> None:
    refuses_text("array", "is empty", "x" * 400, "", "…")


def test_the_trace_of_a_json_condition_has_the_text_and_the_error() -> None:
    tree = parse_tree(
        group(
            "all",
            cond("array", "length equals", "[1, 2]", "2"),
            cond("object", "has key", "[1]", "a"),
        )
    )
    result = evaluate_tree(tree)
    assert result.passed is None
    first, second = result.conditions
    assert (first.result, first.error) == (True, None)
    assert second.result is None and second.error is not None
    assert "is an array, not an object" in second.error
    assert result.error is not None and result.error.startswith("items[1]: ")


def test_the_tree_accepts_the_new_types_and_refuses_an_operator_of_another_type() -> None:
    parse_tree(
        group("all", cond("array", "contains", "[1]", "1"), cond("object", "has key", "{}", "a"))
    )
    with pytest.raises(ConditionTreeError, match="does not belong to type 'array'"):
        parse_tree(group("all", cond("array", "equals", "[]", "[]")))
    with pytest.raises(ConditionTreeError, match="does not belong to type 'object'"):
        parse_tree(group("all", cond("object", "contains", "{}", "a")))
