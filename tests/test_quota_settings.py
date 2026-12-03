"""The settings of the weighted quota (ADR-128, card #365 stage 1): kept in the personal settings, read and written through the API.

Stage 1 has no effect on any start: a test below starts executions over a tiny quota.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import personal_settings
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.ui.forms import FORMS
from tests.helpers import make_task, slow_pipeline
from tests.test_integration import HEADERS, TOKEN

URL = "/api/settings/personal"
DEFAULTS = {
    "execution_quota": None,
    "quota_weight_claude_code": 1.0,
    "quota_weight_opencode": 0.9,
    "quota_weight_internal": 0.2,
}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _put(client: TestClient, **changes: Any) -> Any:
    return client.put(URL, json=changes)


def _shown(client: TestClient) -> dict[str, Any]:
    body = client.get(URL).json()
    return {name: body[name] for name in DEFAULTS}


def test_the_quota_is_off_and_the_weights_are_the_owners_until_set(api: TestClient) -> None:
    assert _shown(api) == DEFAULTS
    assert {name: personal_settings.defaults()[name] for name in DEFAULTS} == DEFAULTS


def test_the_weight_fields_start_at_zero_and_their_help_says_zero_takes_no_place() -> None:
    fields = {f.key: f for s in FORMS["personal"].sections for f in s.fields}
    for name in DEFAULTS:
        if name == "execution_quota":
            assert fields[name].min == 0.1  # the quota is off or more than 0
            continue
        assert fields[name].min == 0, name
        assert "0 takes no place" in str(fields[name].help), name


def test_the_conversion_line_is_drawn_from_the_weights_and_is_no_setting() -> None:
    fields = {f.key: f for s in FORMS["personal"].sections for f in s.fields}
    assert fields["quota_conversion"].widget == "quota-conversion"
    assert "quota_conversion" not in personal_settings.defaults()  # a display, nothing to store


def test_a_quota_and_weights_are_kept_and_read_on_both_prefixes(api: TestClient) -> None:
    done = _put(
        api,
        execution_quota=2.5,
        quota_weight_claude_code=1,
        quota_weight_opencode=0.85,
        quota_weight_internal=0.25,
    )
    assert done.status_code == 200
    expected = {
        "execution_quota": 2.5,
        "quota_weight_claude_code": 1.0,
        "quota_weight_opencode": 0.85,
        "quota_weight_internal": 0.25,
    }
    assert _shown(api) == expected
    over_v1 = api.get("/api/v1/settings/personal").json()
    assert {name: over_v1[name] for name in expected} == expected
    assert _put(api, execution_quota=None).status_code == 200  # null switches the quota off
    assert _shown(api)["execution_quota"] is None
    assert _shown(api)["quota_weight_opencode"] == 0.85  # a field that is left out keeps its value


@pytest.mark.parametrize("value", [0, -1, 1000, 1.234, "a", True])
def test_a_quota_outside_its_bounds_is_refused(api: TestClient, value: Any) -> None:
    refused = _put(api, execution_quota=value)
    assert refused.status_code == 422, value
    assert _shown(api)["execution_quota"] is None


def test_a_quota_refusal_says_what_is_allowed(api: TestClient) -> None:
    refused = _put(api, execution_quota=0)
    assert "Execution quota: use a number more than 0 with at most two decimals" in str(
        refused.json()
    )


@pytest.mark.parametrize("name", [n for n in DEFAULTS if n != "execution_quota"])
@pytest.mark.parametrize("value", [-0.5, -1, 0.001, 1.234, 101, "a", True, None])
def test_a_weight_must_be_at_least_zero_with_two_decimals_and_cannot_be_cleared(
    api: TestClient, name: str, value: Any
) -> None:
    refused = _put(api, **{name: value})
    assert refused.status_code == 422, (name, value)
    assert _shown(api) == DEFAULTS


@pytest.mark.parametrize("name", [n for n in DEFAULTS if n != "execution_quota"])
@pytest.mark.parametrize("value", [0, 0.0, 0.01, 100])
def test_a_weight_may_be_zero_which_takes_no_place(api: TestClient, name: str, value: Any) -> None:
    assert _put(api, **{name: value}).status_code == 200, (name, value)
    assert _shown(api)[name] == value


def test_a_weight_refusal_says_zero_is_allowed(api: TestClient) -> None:
    refused = _put(api, quota_weight_internal=-1)
    assert (
        "Weight of the internal runner: use a number of at least 0 with at most two decimals"
        in str(refused.json())
    )


def test_the_quota_has_no_effect_on_a_start_in_stage_1(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    assert _put(api, execution_quota=0.1).status_code == 200  # less than any one weight
    for task in (first, second):
        started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
        assert started.status_code == 201
    for task in (first, second):
        api.post(f"/api/tasks/{task['id']}/run/stop")
