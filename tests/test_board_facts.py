"""What the board's HTML holds of the structure facts at first paint: the lane count and the archive root."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from tests.board_facts_helpers import HTML, card, lanes_of


def _archive_root(html: str) -> str:
    found = re.search(r"<div [^>]*data-archive-view[^>]*>", html)
    assert found, "no archive root"
    return found.group(0)


def test_the_lane_count_at_first_paint_is_the_number_of_visible_cards(client: TestClient) -> None:
    lane = lanes_of(client)[0]["id"]
    card(client, "one", lane)
    gone = card(client, "two", lane)
    client.post(f"/api/tasks/{gone['id']}/archive")

    html = client.get("/", headers=HTML).text
    section = re.search(rf'<section[^>]*data-lane="{lane}".*?</section>', html, re.S)
    assert section
    assert re.search(r'class="lane__count"[^>]*>1<', section.group(0))
    assert section.group(0).count('class="lane__loading-card"') == 1


def test_the_archive_root_holds_the_total_and_the_page_size_and_the_total_is_the_archives(
    client: TestClient,
) -> None:
    lane = lanes_of(client)[0]["id"]
    for n in range(3):
        c = card(client, f"c{n}", lane)
        if n:
            client.post(f"/api/tasks/{c['id']}/archive")

    root = _archive_root(client.get("/", headers=HTML).text)
    total = client.get("/api/tasks?archived=only&limit=1").headers["X-Total-Count"]
    assert f'data-total="{total}"' in root and total == "2"
    assert re.search(r'data-page-size="\d+"', root)
    assert client.get("/api/board/manifest").json()["archive"]["total"] == int(total)
