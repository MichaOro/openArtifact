"""The personal settings (ADR-062): what exists and its default is the form manifest; the API reads and writes it; the
setting *Mark resolved references* decides whether the server sends marked segments with an artifact."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import personal_settings
from openartifact.api.settings import PersonalSettingsRead, PersonalSettingsWrite
from openartifact.ui.forms import FORMS

URL = "/api/settings/personal"
STORAGE = {
    "storage_keep_executions": None,
    "storage_step_data_days": None,
    "storage_workbench_days": None,
    "storage_run_data_mib": None,
    "storage_step_output_kib": None,
    "storage_run_output_kib": None,
    "storage_clean_interval_hours": None,
    "storage_warn_mib": None,
}  # the Data storage settings (ADR-084): all empty by default
QUOTA = {
    "execution_quota": None,
    "quota_weight_claude_code": 1.0,
    "quota_weight_opencode": 0.9,
    "quota_weight_internal": 0.2,
}  # the weighted quota (ADR-128): off, the owner's weights
NOTIFICATIONS = {
    "notification_duration_success": None,
    "notification_duration_info": None,
    "notification_duration_warning": None,
    "notification_duration_error": None,
    "notification_max_visible": None,
}  # the display of the temporary notifications: empty is the default (5, 5, 8, 8 seconds and 4 at once)
OFF = {
    "mark_resolved_references": False,
    "show_stop_switch": False,
    "board_view": "classic",
    "board_groups_open": "closed",
    "board_progress": "both",
    "max_parallel_executions": None,
    "decimal_separator": ".",
    **QUOTA,
    **STORAGE,
    **NOTIFICATIONS,
}  # every setting at its default


def test_the_models_and_the_manifest_declare_the_same_settings() -> None:
    manifest = personal_settings.defaults()
    assert set(PersonalSettingsRead.model_fields) == set(manifest)
    assert set(PersonalSettingsWrite.model_fields) == set(manifest)
    # the one place that declares a default is the manifest: the model takes it from there
    for name, default in manifest.items():
        assert PersonalSettingsRead.model_fields[name].default == default, name
    assert (
        manifest
        == {
            "mark_resolved_references": False,
            "show_stop_switch": False,
            "board_view": "classic",
            "board_groups_open": "closed",
            "board_progress": "both",
            "max_parallel_executions": None,
            "decimal_separator": ".",
            **QUOTA,
            **STORAGE,
            **NOTIFICATIONS,
        }
    )  # card #454 added the decimal separator; ADR-076 added the second, ADR-095 the board view, ADR-100 the limit, ADR-084 the seven of Data storage, ADR-109 add. 2 the parent progress, ADR-128 the weighted quota
    field = FORMS["personal"].sections[0].fields[0]
    assert (field.key, field.widget) == ("mark_resolved_references", "switch")


def test_a_setting_that_was_never_set_has_its_default(client: TestClient) -> None:
    assert client.get(URL).json() == OFF


def test_a_setting_is_changed_kept_and_published(
    client: TestClient, published: list[tuple[str, dict[str, Any]]]
) -> None:
    changed = client.put(URL, json={"mark_resolved_references": True})
    assert changed.status_code == 200 and changed.json() == {
        **OFF,
        "mark_resolved_references": True,
    }
    assert client.get(URL).json() == {**OFF, "mark_resolved_references": True}  # stored
    assert (
        "settings.changed",
        {"personal": {**OFF, "mark_resolved_references": True}},
    ) in published
    assert client.put(URL, json={}).json() == {
        **OFF,
        "mark_resolved_references": True,
    }  # left out: kept
    assert client.put(URL, json={"mark_resolved_references": False}).json() == OFF


@pytest.mark.parametrize(
    "body",
    [{"mark_resolved_references": "banana"}, {"mark_resolved_references": 1}, {"other": True}],
)
def test_a_wrong_value_or_an_unknown_setting_is_refused(
    client: TestClient, body: dict[str, Any]
) -> None:
    refused = client.put(URL, json=body)
    assert refused.status_code == 422, refused.text
    assert client.get(URL).json() == OFF  # nothing was written


# ── what the server sends with an artifact ──────────────────────────


def _artifact(client: TestClient) -> dict[str, Any]:
    fields = [{"name": "secret", "label": "Secret", "kind": "text"}]
    assert client.put("/api/artifact-fields", json={"fields": fields}).status_code == 200
    made = client.post(
        "/api/tasks",
        json={
            "title": "A",
            "body": "The word is ${card.secret}, so be quiet.",
            "fields": {"secret": "bye"},
        },
    )
    assert made.status_code == 201, made.text
    return made.json()  # type: ignore[no-any-return]


def test_without_the_setting_there_are_no_segments(client: TestClient) -> None:
    task = _artifact(client)
    one = client.get(f"/api/tasks/{task['id']}").json()
    assert one["body_resolved"] == "The word is bye, so be quiet."
    assert one["body_resolved_segments"] is None
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == task["id"])
    assert listed["preview"] and listed["preview_segments"] is None


def test_with_the_setting_the_server_tells_filled_in_text_from_written_text(
    client: TestClient,
) -> None:
    task = _artifact(client)
    client.put(URL, json={"mark_resolved_references": True}).raise_for_status()
    one = client.get(f"/api/tasks/{task['id']}").json()
    assert one["body_resolved_segments"] == [
        {"text": "The word is ", "resolved": False},
        {"text": "bye", "resolved": True},
        {"text": ", so be quiet.", "resolved": False},
    ]
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == task["id"])
    assert any(s["resolved"] for s in listed["preview_segments"])  # the board's cards too
    # a body without a reference has nothing to mark
    plain = client.post("/api/tasks", json={"title": "B", "body": "Nothing to fill."}).json()
    assert client.get(f"/api/tasks/{plain['id']}").json()["body_resolved_segments"] is None


def test_every_data_storage_setting_is_empty_by_default_so_nothing_changes(
    client: TestClient,
) -> None:
    """ADR-084: a user who never opens the section gets today's behaviour (every limit empty)."""
    body = client.get(URL).json()
    assert {k: v for k, v in body.items() if k.startswith("storage_")} == STORAGE


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("storage_keep_executions", -1),
        ("storage_keep_executions", 100001),
        ("storage_step_data_days", 0),
        # the most of a stored output follows the size of a value: 960 and 1024 Ki characters at the default size (card #632 WP5; it was 256 for a step)
        ("storage_step_output_kib", 961),
        ("storage_run_output_kib", 1025),
        ("storage_clean_interval_hours", 0),
        ("storage_warn_mib", 0),
    ],
)
def test_a_data_storage_limit_outside_its_bounds_is_refused_in_plain_words(
    client: TestClient, name: str, bad: int
) -> None:
    response = client.put(URL, json={name: bad})
    assert response.status_code == 422
    assert "use a number from" in response.text and "or leave it empty" in response.text
    assert client.get(URL).json()[name] is None  # nothing was stored


def test_the_most_of_a_stored_output_follows_the_size_of_a_value_stored_now(
    client: TestClient,
) -> None:
    """Card #632 WP5: at a larger size of a value the limits of a stored output may be larger, and the message names the most."""
    refused = client.put(URL, json={"storage_step_output_kib": 961})
    assert refused.status_code == 422
    assert (
        "Longest stored output of a step (Ki characters): use a number from 1 to 960, or leave it empty"
        in refused.text
    )
    assert client.put("/api/settings/run-limits", json={"value_max_kib": 1024}).status_code == 200
    assert client.put(URL, json={"storage_step_output_kib": 1024}).status_code == 200
    assert client.put(URL, json={"storage_step_output_kib": 1025}).status_code == 422
    assert client.put(URL, json={"storage_run_output_kib": 1088}).status_code == 200
    assert client.put(URL, json={"storage_run_output_kib": 1089}).status_code == 422


def test_a_data_storage_limit_is_stored_and_null_clears_it(client: TestClient) -> None:
    assert (
        client.put(URL, json={"storage_step_output_kib": 64}).json()["storage_step_output_kib"]
        == 64
    )
    assert client.get(URL).json()["storage_step_output_kib"] == 64
    assert (
        client.put(URL, json={"storage_step_output_kib": None}).json()["storage_step_output_kib"]
        is None
    )


def test_the_board_view_is_classic_until_set_and_takes_only_the_two_views(
    client: TestClient,
) -> None:
    assert client.get(URL).json()["board_view"] == "classic"
    assert client.put(URL, json={"board_view": "grouped"}).json()["board_view"] == "grouped"
    assert client.get(URL).json()["board_view"] == "grouped"  # stored
    assert (
        client.put(URL, json={"mark_resolved_references": True}).json()["board_view"] == "grouped"
    )  # left out: kept
    for refused in ("clustered", "", None, 1):
        answer = client.put(URL, json={"board_view": refused})
        assert answer.status_code == 422, refused
    assert client.get(URL).json()["board_view"] == "grouped"  # a refused value changed nothing
    assert client.put(URL, json={"board_view": "classic"}).json()["board_view"] == "classic"


def test_the_parent_progress_is_bar_and_number_until_set_and_takes_only_both_bar_or_number(
    client: TestClient,
) -> None:
    """The setting *Parent progress* (ADR-109 addendum 2, the owner's release of 2026-11-28)."""
    assert client.get(URL).json()["board_progress"] == "both"
    assert client.put(URL, json={"board_progress": "bar"}).json()["board_progress"] == "bar"
    assert client.get(URL).json()["board_progress"] == "bar"  # stored
    assert (
        client.put(URL, json={"board_view": "grouped"}).json()["board_progress"] == "bar"
    )  # left out: kept
    for refused in ("none", "", None, 1, True):
        assert client.put(URL, json={"board_progress": refused}).status_code == 422, refused
    assert client.get(URL).json()["board_progress"] == "bar"  # a refused value changed nothing


def test_the_accordion_default_is_closed_until_set_and_takes_only_closed_or_open(
    client: TestClient,
) -> None:
    assert client.get(URL).json()["board_groups_open"] == "closed"
    assert client.put(URL, json={"board_groups_open": "open"}).json()["board_groups_open"] == "open"
    assert client.get(URL).json()["board_groups_open"] == "open"  # stored
    left_out = client.put(URL, json={"board_view": "grouped"}).json()
    assert left_out["board_groups_open"] == "open"  # left out: kept
    for refused in ("expanded", "", None, 1, True):
        assert client.put(URL, json={"board_groups_open": refused}).status_code == 422, refused
    assert client.get(URL).json()["board_groups_open"] == "open"  # a refused value changed nothing


def test_the_accordion_setting_is_greyed_unless_the_board_view_is_grouped() -> None:
    fields = {f.key: f for section in FORMS["personal"].sections for f in section.fields}
    field = fields["board_groups_open"]
    assert field.enabled_when is not None
    assert (field.enabled_when.field, field.enabled_when.equals) == ("board_view", "grouped")
    assert field.disabled_help  # the reason is declared; the window shows it under the field


def test_the_decimal_separator_is_a_point_until_set_and_takes_only_a_point_or_a_comma(
    client: TestClient, published: list[tuple[str, dict[str, Any]]]
) -> None:
    """The setting *Decimal separator* (card #454): a field with a default, so it is never null (unlike a limit that may be cleared; card #365)."""
    assert client.get(URL).json()["decimal_separator"] == "."
    assert client.put(URL, json={"decimal_separator": ","}).json()["decimal_separator"] == ","
    assert client.get(URL).json()["decimal_separator"] == ","  # stored
    assert (
        client.put(URL, json={"board_view": "grouped"}).json()["decimal_separator"] == ","
    )  # left out: kept
    assert (
        "settings.changed",
        {"personal": {**OFF, "board_view": "grouped", "decimal_separator": ","}},
    ) in published
    for refused in (";", "", None, 1, True, ",,"):
        assert client.put(URL, json={"decimal_separator": refused}).status_code == 422, refused
    assert client.get(URL).json()["decimal_separator"] == ","  # a refused value changed nothing
    client.put(URL, json={"board_view": "classic"})
    assert client.put(URL, json={"decimal_separator": "."}).json() == OFF  # back to the default


def test_the_decimal_separator_is_a_select_with_a_point_default_and_a_help_that_names_the_conditions() -> (
    None
):
    fields = {f.key: f for section in FORMS["personal"].sections for f in section.fields}
    field = fields["decimal_separator"]
    assert (field.widget, field.default) == ("select", ".")
    assert [o.value for o in field.options] == [".", ","]
    assert field.help is not None and "conditions" in field.help and "error" in field.help


# ── the display of the notifications ─────────────────────────────────


def test_the_notification_settings_are_empty_by_default_and_their_numbers_are_in_the_manifest() -> (
    None
):
    fields = {
        f.key: f
        for section in FORMS["personal"].sections
        for f in section.fields
        if f.key in NOTIFICATIONS
    }
    assert list(fields) == list(NOTIFICATIONS), "all five, in this order, in one section"
    assert {f.config["default_value"] for f in fields.values()} == {4, 5, 8}
    assert [fields[k].config["default_value"] for k in list(NOTIFICATIONS)] == [5, 5, 8, 8, 4]
    assert {f.widget for f in fields.values()} == {"limit"}, (
        "the default shown, and a way back to it"
    )
    assert [(f.min, f.max) for f in fields.values()] == [(2, 60)] * 4 + [(1, 10)]
    assert {
        s.key for s in FORMS["personal"].sections if fields["notification_max_visible"] in s.fields
    } == {"notifications"}


def test_the_numbers_of_the_page_are_the_numbers_of_the_manifest() -> None:
    """The page falls back to its own numbers when a setting is empty; they must be the ones the form shows as the default."""
    import re
    from pathlib import Path

    source = (
        Path(__file__).resolve().parent.parent
        / "openartifact/static/js/components/notification-model.js"
    ).read_text(encoding="utf-8")
    durations = re.search(r"DEFAULT_SECONDS = \{([^}]*)\}", source)
    assert durations is not None
    seconds = {k: int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", durations.group(1))}
    shown = re.search(r"DEFAULT_MAX_VISIBLE = (\d+)", source)
    assert shown is not None
    manifest = {
        f.key: f.config["default_value"]
        for section in FORMS["personal"].sections
        for f in section.fields
        if f.key in NOTIFICATIONS
    }
    assert {f"notification_duration_{k}": v for k, v in seconds.items()} | {
        "notification_max_visible": int(shown.group(1))
    } == manifest


def test_a_notification_setting_is_changed_kept_and_cleared_back_to_the_default(
    client: TestClient, published: list[tuple[str, dict[str, Any]]]
) -> None:
    changed = client.put(
        URL, json={"notification_duration_error": 20, "notification_max_visible": 2}
    )
    assert changed.status_code == 200, changed.text
    expected = {**OFF, "notification_duration_error": 20, "notification_max_visible": 2}
    assert changed.json() == expected
    assert client.get(URL).json() == expected  # stored
    assert ("settings.changed", {"personal": expected}) in published
    assert client.put(URL, json={"notification_duration_error": None}).json() == {
        **OFF,
        "notification_max_visible": 2,
    }  # null is the way back to the default


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("notification_duration_success", 1),
        ("notification_duration_info", 61),
        ("notification_duration_warning", 0),
        ("notification_duration_error", -5),
        ("notification_max_visible", 0),
        ("notification_max_visible", 11),
    ],
)
def test_a_notification_number_out_of_its_bounds_is_refused_in_words(
    client: TestClient, name: str, value: int
) -> None:
    refused = client.put(URL, json={name: value})
    assert refused.status_code == 422, refused.text
    assert "use a number from" in str(refused.json()["detail"])
    assert client.get(URL).json() == OFF  # nothing was written


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [
        ("notification_duration_success", 2, 60),
        ("notification_duration_info", 2, 60),
        ("notification_duration_warning", 2, 60),
        ("notification_duration_error", 2, 60),
        ("notification_max_visible", 1, 10),
    ],
)
def test_the_bounds_themselves_are_allowed(
    client: TestClient, name: str, low: int, high: int
) -> None:
    for value in (low, high):
        assert client.put(URL, json={name: value}).json()[name] == value
