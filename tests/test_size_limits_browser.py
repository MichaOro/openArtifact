"""The content length reaches the browser, and a lower length is counted before it is saved (card #647, card #632 WP3b, ADR-178 addendum 4).

Every page carries the content length stored now in one block (``<script type="application/json" id="size-limits">``, read when the page is
rendered: ``i18n/web.py`` ``size_limits_json``), which ``static/js/limits.js`` is the one reader of; a change applies to the next page, without a
restart. The content fields of the pages (a card's text, the comment box, the prompts of an agent) carry no ``maxlength``, which would cut a paste:
they are marked as content texts and the browser counts them against that length. ``GET /api/settings/run-limits`` gives the lengths of the saved
texts longer than the standard (``long_texts``), so the Execution tab says how many a lower length leaves longer; they stay whole."""

from __future__ import annotations

import json
import re

from fastapi.testclient import TestClient

from openartifact.engine import limits as size_limits
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import make_task, post

URL = "/api/settings/run-limits"
RAISED = 150_000
BLOCK = re.compile(r'<script type="application/json" id="size-limits">(.*?)</script>', re.DOTALL)
NONE_LONGER: dict[str, list[int]] = {"cards": [], "comments": [], "agent_prompts": []}


def _page_limits(client: TestClient, path: str) -> dict[str, int]:
    page = client.get(path)
    assert page.status_code == 200, path
    found = BLOCK.findall(page.text)
    assert len(found) == 1, f"{path}: one block of the sizes"
    return dict(json.loads(found[0]))


def _set(client: TestClient, length: int) -> dict[str, object]:
    answer = client.put(URL, json={"content_max_chars": length})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_every_page_carries_the_content_length_stored_now(client: TestClient) -> None:
    paths = ["/", "/settings/personal", "/agents/x", "/actions"]
    for path in paths:
        assert _page_limits(client, path) == {"content_max_chars": BODY_MAX_LENGTH}, path
    _set(client, RAISED)
    for path in paths:  # the next page has it, no restart
        assert _page_limits(client, path) == {"content_max_chars": RAISED}, path
    _set(client, BODY_MAX_LENGTH)
    assert _page_limits(client, "/") == {"content_max_chars": BODY_MAX_LENGTH}


def test_the_block_is_read_in_the_request_and_is_the_standard_outside_one() -> None:
    from openartifact.i18n.web import size_limits as page_sizes

    assert page_sizes() == {
        "content_max_chars": BODY_MAX_LENGTH
    }  # nothing entered: the standard, never less
    with size_limits.frozen(size_limits.RunLimits(content_max_chars=RAISED)):
        assert page_sizes() == {"content_max_chars": RAISED}


def _tag(page: str, pattern: str) -> str:
    found = re.search(pattern, page)
    assert found is not None, pattern
    return found.group(0)


def test_the_content_fields_are_marked_and_have_no_maxlength_that_would_cut_a_paste(
    client: TestClient,
) -> None:
    _set(client, RAISED)
    board = client.get("/").text
    agent = post(client, "/api/agents", name="Long", draft={"user_prompt": "Hi"})
    editor = client.get(f"/agents/{agent['id']}").text
    fields = [
        _tag(board, r'<textarea[^>]*name="body"[^>]*>'),  # the card's text in the artifact dialog
        _tag(board, r'<textarea[^>]*id="comment-input"[^>]*>'),
        _tag(editor, r'<textarea[^>]*id="ag-user"[^>]*>'),
        _tag(editor, r'<textarea[^>]*id="ag-system"[^>]*>'),
    ]
    for tag in fields:
        assert "data-content-text" in tag, tag
        assert "maxlength" not in tag, tag
    assert str(BODY_MAX_LENGTH) not in "".join(fields)


def test_the_execution_tab_has_the_content_length_first_in_the_column_sizes(
    client: TestClient,
) -> None:
    page = client.get("/settings/personal").text
    sizes = page[page.index("data-sizes") :]
    names = re.findall(r'<input class="field__control" id="[^"]+" name="([a-z_]+)"', sizes)
    assert names == ["content_max_chars", "value_max_kib", "context_default_kib"]
    field = _tag(sizes, r'<input[^>]*name="content_max_chars"[^>]*>')
    assert 'min="100000"' in field and 'max="250000"' in field
    assert 'data-field-warning="content_max_chars"' in sizes
    assert 'data-field-error="content_max_chars"' in sizes


def test_the_saved_texts_longer_than_the_standard_are_measured_and_stay_whole_when_the_length_is_lowered(
    client: TestClient,
) -> None:
    assert (
        client.get(URL).json()["long_texts"] == NONE_LONGER
    )  # at the standard nothing can be longer
    _set(client, RAISED)
    card = post(client, "/api/tasks", title="Long", body="b" * RAISED)
    short = make_task(client)
    comment = post(client, f"/api/tasks/{short['id']}/comments", body="c" * 130_000)
    post(
        client, f"/api/tasks/{short['id']}/comments", body="c" * BODY_MAX_LENGTH
    )  # exactly the standard: not longer
    agent = post(
        client,
        "/api/agents",
        name="Long",
        draft={"user_prompt": "u" * 120_000, "system_prompt": "s" * 101_000},
    )
    post(client, "/api/agents", name="Short", draft={"user_prompt": "Hi"})
    expected = {"cards": [RAISED], "comments": [130_000], "agent_prompts": [120_000, 101_000]}
    assert client.get(URL).json()["long_texts"] == expected

    lowered = _set(client, BODY_MAX_LENGTH)  # lowering is taken: nothing refuses it, nothing is cut
    assert lowered["content_max_chars"] == BODY_MAX_LENGTH
    assert lowered["long_texts"] == expected  # the answer of the Save still names them
    assert lowered["notes"] == client.get(URL).json()["notes"]
    assert client.get(f"/api/tasks/{card['id']}").json()["body"] == "b" * RAISED
    comments = client.get(f"/api/tasks/{short['id']}/comments").json()
    assert any(c["id"] == comment["id"] and c["body"] == "c" * 130_000 for c in comments)
    draft = client.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert len(draft["user_prompt"]) == 120_000 and len(draft["system_prompt"]) == 101_000


def test_a_text_is_measured_in_characters_as_the_check_counts_them(client: TestClient) -> None:
    _set(client, RAISED)
    wide = (
        "😀" * 100_001
    )  # four bytes each in UTF-8: SQLite's length counts characters, as len() does
    post(client, "/api/tasks", title="Wide", body=wide)
    assert client.get(URL).json()["long_texts"]["cards"] == [100_001]
