"""The weighted quota of executions (ADR-128, card #365 stage 1): the pure arithmetic, with the owner's examples.

Weights in session points: Claude Code 1.0, OpenCode 0.9, the internal runner 0.2. Nothing here touches the engine.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest

from openartifact.engine import quota
from openartifact.engine.quota import CLAUDE_CODE, INTERNAL, OPENCODE

W = quota.DEFAULT_WEIGHTS


def test_the_default_weights_are_the_owners() -> None:
    expected = {CLAUDE_CODE: Decimal("1.0"), OPENCODE: Decimal("0.9"), INTERNAL: Decimal("0.2")}
    assert dict(W) == expected


def test_used_adds_the_weights_without_float_errors() -> None:
    assert quota.used([], W) == Decimal("0")
    assert quota.used([INTERNAL, INTERNAL], W) == Decimal("0.4")
    assert quota.used([CLAUDE_CODE, OPENCODE], W) == Decimal("1.9")
    # 0.1 + 0.2 style sums stay exact (a binary float would give 0.30000000000000004)
    assert quota.used([INTERNAL] * 3, {**W, INTERNAL: Decimal("0.1")}) == Decimal("0.3")


def test_quota_2_claude_and_opencode_fit_together() -> None:
    assert quota.fits([CLAUDE_CODE], OPENCODE, Decimal(2), W)  # 1.9


def test_quota_2_claude_and_five_internal_fit_exactly() -> None:
    running = [CLAUDE_CODE, *[INTERNAL] * 4]
    assert quota.fits(running, INTERNAL, 2, W)  # 1.0 + 5 * 0.2 = 2.0, the limit itself fits
    assert not quota.fits([*running, INTERNAL], INTERNAL, 2, W)  # 2.2


def test_quota_2_claude_opencode_and_one_internal_do_not_fit() -> None:
    assert not quota.fits([CLAUDE_CODE, OPENCODE], INTERNAL, 2, W)  # 2.1


def test_two_internal_running_leave_room_for_one_claude_but_then_not_for_opencode() -> None:
    running = [INTERNAL, INTERNAL]  # 0.4
    assert quota.fits(running, CLAUDE_CODE, 2, W)  # 1.4
    assert not quota.fits([*running, CLAUDE_CODE], OPENCODE, 2, W)  # 2.3


def test_quota_4_mixes() -> None:
    assert quota.fits([CLAUDE_CODE] * 3, CLAUDE_CODE, 4, W)  # 4.0
    assert not quota.fits([CLAUDE_CODE] * 4, CLAUDE_CODE, 4, W)
    four_opencode = [OPENCODE] * 4  # 3.6, rest 0.4 = two internal
    assert quota.used(four_opencode, W) == Decimal("3.6")
    assert quota.fits(four_opencode, INTERNAL, 4, W)
    assert quota.fits([*four_opencode, INTERNAL], INTERNAL, 4, W)
    assert not quota.fits([*four_opencode, INTERNAL, INTERNAL], INTERNAL, 4, W)
    mixed = [CLAUDE_CODE] * 2 + [OPENCODE] * 2  # 3.8, rest 0.2 = one internal
    assert quota.used(mixed, W) == Decimal("3.8")
    assert quota.fits(mixed, INTERNAL, 4, W)
    assert not quota.fits([*mixed, INTERNAL], INTERNAL, 4, W)
    assert not quota.fits(mixed, OPENCODE, 4, W)  # 4.7


def test_a_start_that_ends_exactly_at_the_quota_fits() -> None:
    assert quota.fits([OPENCODE], INTERNAL, Decimal("1.1"), W)  # 0.9 + 0.2 = 1.1
    assert not quota.fits([OPENCODE], INTERNAL, Decimal("1.09"), W)


def test_a_single_start_heavier_than_the_whole_quota_never_fits() -> None:
    assert not quota.fits([], CLAUDE_CODE, Decimal("0.5"), W)
    assert quota.fits([], INTERNAL, Decimal("0.5"), W)


def test_no_quota_means_no_limit() -> None:
    crowd = [CLAUDE_CODE] * 500
    assert quota.fits(crowd, CLAUDE_CODE, None, W)
    assert quota.fits(crowd, OPENCODE, 0, W)  # 0 is "no limit" like an empty field


def test_a_float_quota_and_float_weights_are_read_as_written() -> None:
    weights = {CLAUDE_CODE: 1.0, OPENCODE: 0.9, INTERNAL: 0.2}
    assert quota.fits(
        [CLAUDE_CODE, INTERNAL], INTERNAL, 1.4, weights
    )  # 0.2 + 1.0 + 0.2 = 1.4 on floats it would be 1.4000000000000001
    assert not quota.fits([CLAUDE_CODE, INTERNAL], INTERNAL, 1.39, weights)


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown kind 'gemini'"):
        quota.fits([], "gemini", 2, W)
    with pytest.raises(ValueError, match="unknown kind 'gemini'"):
        quota.used(["gemini"], W)


def test_a_weight_is_at_least_zero_with_at_most_two_decimals() -> None:
    assert quota.check_weight(0.9) == Decimal("0.9")
    assert quota.check_weight("0.25") == Decimal("0.25")
    assert quota.check_weight(3) == Decimal(3)
    assert quota.check_weight(0) == Decimal(0)  # card #435: 0 takes no place
    assert quota.check_weight("0.00") == Decimal(0)
    for bad in (-1, -0.01, 0.001, 1.234):
        with pytest.raises(ValueError, match="at least 0 with at most two decimals"):
            quota.check_weight(bad)
    for not_a_number in (True, None, "x", float("nan"), float("inf")):
        with pytest.raises(ValueError, match="a number"):
            quota.check_weight(not_a_number)


def test_the_quota_itself_is_more_than_zero_with_at_most_two_decimals() -> None:
    assert quota.check_quota(0.1) == Decimal("0.1")
    for bad in (0, -1, 1.234):
        with pytest.raises(ValueError, match="more than 0 with at most two decimals"):
            quota.check_quota(bad)


def test_the_conversion_table_is_derived_from_the_weights() -> None:
    table = quota.conversion_table(W)
    # one row is "1 of this equals so many of that"
    assert table[CLAUDE_CODE][OPENCODE] == Decimal("1.11")
    assert table[CLAUDE_CODE][INTERNAL] == Decimal("5.00")
    assert table[OPENCODE][CLAUDE_CODE] == Decimal("0.90")
    assert table[OPENCODE][INTERNAL] == Decimal("4.50")
    assert table[INTERNAL][CLAUDE_CODE] == Decimal("0.20")
    assert table[INTERNAL][OPENCODE] == Decimal(
        "0.22"
    )  # the owner said 0.25: not reachable with 0.9 and 0.2 on one scale
    for kind in W:
        assert table[kind][kind] == Decimal("1.00")


def test_the_conversion_table_follows_a_change_of_a_weight_and_never_contradicts_itself() -> None:
    table = quota.conversion_table({CLAUDE_CODE: 1, OPENCODE: 0.8, INTERNAL: 0.25})
    assert table[INTERNAL][OPENCODE] == Decimal("0.31")  # 0.25 / 0.8 = 0.3125
    assert table[CLAUDE_CODE][OPENCODE] == Decimal("1.25")
    assert table[INTERNAL][CLAUDE_CODE] == Decimal("0.25")
    # the two directions of a pair are reciprocal up to the rounding of the display
    for a in table:
        for b in table:
            there, back = cast(Decimal, table[a][b]), cast(Decimal, table[b][a])
            assert abs(there * back - 1) < Decimal("0.05")


# ── a weight of 0 takes no place (card #435) ──────────────────────────


def test_the_conversion_table_has_no_number_where_a_weight_is_zero() -> None:
    table = quota.conversion_table({CLAUDE_CODE: 1, OPENCODE: 0.9, INTERNAL: 0})
    assert table[CLAUDE_CODE][OPENCODE] == Decimal("1.11")
    for kind in (CLAUDE_CODE, OPENCODE):  # no "1 Claude = infinity internal"
        assert table[kind][INTERNAL] is None
    for kind in quota.KINDS:  # and "1 internal = 0 of anything" is said as "takes no place"
        assert table[INTERNAL][kind] is None
    assert quota.takes_no_place(INTERNAL, {CLAUDE_CODE: 1, OPENCODE: 0.9, INTERNAL: 0})
    assert not quota.takes_no_place(CLAUDE_CODE, {CLAUDE_CODE: 1, OPENCODE: 0.9, INTERNAL: 0})


def test_when_all_weights_are_zero_there_is_no_conversion_at_all() -> None:
    zero: dict[str, quota.Number] = {CLAUDE_CODE: 0, OPENCODE: 0, INTERNAL: 0}
    table = quota.conversion_table(zero)
    assert all(table[a][b] is None for a in quota.KINDS for b in quota.KINDS)
    assert all(quota.takes_no_place(kind, zero) for kind in quota.KINDS)


def test_a_kind_of_weight_zero_always_fits_even_when_the_quota_is_full_or_exceeded() -> None:
    weights: dict[str, quota.Number] = {**W, INTERNAL: 0}
    assert quota.fits([CLAUDE_CODE], INTERNAL, 1, weights)  # full to the brim
    assert quota.fits(
        [CLAUDE_CODE, CLAUDE_CODE], INTERNAL, 1, weights
    )  # over it (the quota was lowered)
    assert not quota.fits([CLAUDE_CODE], OPENCODE, 1, weights)  # the others are checked as before
    assert quota.fits_weight(Decimal("5"), Decimal(0), Decimal("1"))


def test_a_kind_of_weight_zero_does_not_count_in_the_mix() -> None:
    weights: dict[str, quota.Number] = {**W, INTERNAL: 0}
    assert quota.used([INTERNAL] * 50 + [CLAUDE_CODE], weights) == Decimal("1")
    assert quota.fits([INTERNAL] * 50 + [OPENCODE], CLAUDE_CODE, 2, weights) is True


def test_with_all_weights_zero_nothing_is_ever_held_back() -> None:
    zero = {CLAUDE_CODE: 0, OPENCODE: 0, INTERNAL: 0}
    assert quota.used(list(quota.KINDS) * 10, zero) == Decimal(0)
    assert all(quota.fits(list(quota.KINDS) * 10, kind, 0.01, zero) for kind in quota.KINDS)


def test_one_weight_above_the_whole_quota_still_never_fits_next_to_zero_weights() -> None:
    weights = {CLAUDE_CODE: 3, OPENCODE: 0, INTERNAL: 0}
    assert not quota.fits([], CLAUDE_CODE, 2, weights)
    assert quota.fits([], OPENCODE, 2, weights)


def test_the_settings_read_a_weight_of_zero_and_keep_it() -> None:
    _, weights = quota.from_settings({"quota_weight_internal": 0, "execution_quota": 2})
    assert weights[INTERNAL] == Decimal(0)
    assert weights[CLAUDE_CODE] == Decimal("1.0")  # the defaults stay for what is not set


def test_the_browser_and_the_server_work_out_the_same_conversion() -> None:
    """The same weights go through ``static/js/components/quota-model.js`` (node) and ``conversion_table``: every number and every
    'takes no place' agrees."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    module = Path(__file__).parent.parent / "openartifact/static/js/components/quota-model.js"
    cases: list[dict[str, quota.Number]] = [
        {CLAUDE_CODE: 1, OPENCODE: 0.9, INTERNAL: 0.2},
        {CLAUDE_CODE: 1, OPENCODE: 0.8, INTERNAL: 0.25},
        {CLAUDE_CODE: 1, OPENCODE: 0.8, INTERNAL: 0.5},
        {CLAUDE_CODE: 1, OPENCODE: 0.9, INTERNAL: 0},
        {CLAUDE_CODE: 0, OPENCODE: 0.9, INTERNAL: 0.01},
        {CLAUDE_CODE: 0.07, OPENCODE: 100, INTERNAL: 0.01},
        {CLAUDE_CODE: 0, OPENCODE: 0, INTERNAL: 0},
    ]
    script = (
        f"import {{conversionRows}} from {json.dumps(module.as_uri())};"
        f"console.log(JSON.stringify({json.dumps(cases)}.map(conversionRows)));"
    )
    out = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    for weights, rows in zip(cases, json.loads(out.stdout), strict=True):
        table = quota.conversion_table(weights)
        for row in rows:
            assert row["free"] is quota.takes_no_place(row["kind"], weights)
            shown = {o["kind"]: Decimal(o["per"]) for o in row["others"]}
            expected = {
                b: v for b, v in table[row["kind"]].items() if b != row["kind"] and v is not None
            }
            assert shown == expected, (weights, row["kind"])
        assert [r["kind"] for r in rows] == list(quota.KINDS)
