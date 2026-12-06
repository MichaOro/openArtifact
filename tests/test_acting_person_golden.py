"""What the personal settings answer for the single operator stays as it was when they are bound to the acting person (ADR-131, add. 17):
the API with stored values and the rendered page."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi.testclient import TestClient

from tests.golden_support import page_without_version

URL = "/api/settings/personal"
STORED: dict[str, Any] = {
    "mark_resolved_references": True,
    "show_stop_switch": True,
    "board_view": "grouped",
    "board_groups_open": "open",
    "board_progress": "bar",
    "max_parallel_executions": 3,
    "decimal_separator": ",",
    "execution_quota": 5.5,
    "quota_weight_claude_code": 2.0,
    "storage_keep_executions": 40,
    "storage_warn_mib": 900,
}
PAGE_SHA256 = "e54a2d91962fff036d9a9722dea1526c7707eaaceb271e4a83f8f1c6944ab77a"


def test_the_api_answers_the_stored_values_as_before(client: TestClient) -> None:
    before = client.get(URL).json()
    put = client.put(URL, json=STORED)
    assert put.status_code == 200, put.text
    expected = {**before, **STORED}
    assert put.json() == expected
    assert client.get(URL).json() == expected


def test_the_personal_page_is_rendered_as_before(client: TestClient) -> None:
    client.put(URL, json=STORED).raise_for_status()
    page = client.get("/settings/personal")
    assert page.status_code == 200
    # the application's version is replaced by a placeholder, so a release changes no golden
    assert hashlib.sha256(page_without_version(page.text).encode()).hexdigest() == PAGE_SHA256
