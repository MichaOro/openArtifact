"""What the personal settings answer for the single operator stays as it was when they are bound to the acting person (ADR-131, add. 17):
the API with stored values and the rendered page. The page is pinned by its hash ``PAGE_SHA256``; a deliberate change of the page is
a change of that line in the same commit (``python3 -m tests.test_acting_person_golden`` writes it: the test's own :func:`capture`
on the client of the ``client`` fixture)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.golden_support import fixture_client, page_without_version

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
PAGE_SHA256 = "59d7026ae06285ba07c7181ef0068d854cb6c882b97dd80566bb195b277f9a2b"


def test_the_api_answers_the_stored_values_as_before(client: TestClient) -> None:
    before = client.get(URL).json()
    put = client.put(URL, json=STORED)
    assert put.status_code == 200, put.text
    expected = {**before, **STORED}
    assert put.json() == expected
    assert client.get(URL).json() == expected


def capture(client: TestClient) -> str:
    """The hash of the personal page with the stored values: the test compares it with ``PAGE_SHA256``,
    ``python3 -m tests.test_acting_person_golden`` writes it there."""
    client.put(URL, json=STORED).raise_for_status()
    page = client.get("/settings/personal")
    assert page.status_code == 200
    # the application's version is replaced by a placeholder, so a release changes no golden
    shown = DICTIONARY.sub(
        r"\1\2", page_without_version(page.text)
    )  # the dictionary has its own golden (the assets golden)
    return hashlib.sha256(shown.encode()).hexdigest()


def test_the_personal_page_is_rendered_as_before(client: TestClient) -> None:
    got = capture(client)
    assert got == PAGE_SHA256, (
        f"The page /settings/personal with the stored values is not what the golden holds (sha256 {got}, PAGE_SHA256 "
        f"{PAGE_SHA256}). If a text, a template, a static file or a page was changed ON PURPOSE, write the golden anew in "
        "the same commit: python3 -m tests.test_acting_person_golden. If not, this change of the page is unintended."
    )


if __name__ == "__main__":
    with fixture_client() as writer_client:
        written = capture(writer_client)
    source = Path(__file__)
    text, count = re.subn(
        r'^PAGE_SHA256 = "[0-9a-f]{64}"$',
        f'PAGE_SHA256 = "{written}"',
        source.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SystemExit(f'{source}: {count} lines PAGE_SHA256 = "<64 hex digits>", expected one')
    source.write_text(text, encoding="utf-8")
