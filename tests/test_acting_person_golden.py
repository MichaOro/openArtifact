"""What the personal settings answer for the single operator stays as it was when they are bound to the acting person (ADR-131, add. 17):
the API with stored values and the rendered page."""

from __future__ import annotations

import hashlib
import re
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
#: The page carries the whole dictionary as JSON; a new text of the application would change the hash of a page that is not about texts.
DICTIONARY = re.compile(r'(<script type="application/json" id="i18n">).*?(</script>)', re.DOTALL)
PAGE_SHA256 = "83a5259a7d4aac97b4f1521e0bfcd860fc1cad457858679bdb23e37c89d27a17"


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
    shown = DICTIONARY.sub(
        r"\1\2", page_without_version(page.text)
    )  # the dictionary has its own golden (the assets golden)
    assert hashlib.sha256(shown.encode()).hexdigest() == PAGE_SHA256
