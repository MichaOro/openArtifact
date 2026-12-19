"""What the server knows it renders into the page (the performance initiative): the Runtimes tab by the role, the collapsed lanes and what the lane
headers show. Nothing of this is added, removed or moved by the page's script after the first paint (tests/e2e/test_first_paint_structure.py)."""

from __future__ import annotations

import re
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.tasks.lane_paint import lane_paints
from openartifact.tasks.schemas import (
    LaneHeaderLaneRead,
    LaneHeaderRead,
    LaneHeaderShow,
    LaneSortRead,
    SortCriterion,
    SortRead,
    SortRule,
)

TOKEN = "first-paint-token-" + "x" * 30
HTML = {"Accept": "text/html"}
BEARER = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def secured(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=BEARER) as c:
        yield c


def _tag(html: str, pattern: str) -> str:
    """The opening tag of the first element that matches ``pattern`` (a regex of its attributes)."""
    found = re.search(rf"<[a-z]+ [^>]*{pattern}[^>]*>", html)
    assert found, f"no element like {pattern}"
    return found.group(0)


def _lane(html: str, title: str) -> str:
    """The markup of the lane whose title is ``title``."""
    sections = re.findall(r"<section class=\"lane .*?</section>", html, flags=re.S)
    return str(
        next(section for section in sections if f'data-lane-name title="{title}"' in section)
    )


# ── the Runtimes tab follows the role ────────────────────────────────


def test_the_runtimes_tab_is_drawn_for_the_operator_without_a_request_first(
    client: TestClient,
) -> None:
    assert "hidden" not in _tag(client.get("/settings/personal").text, 'data-tab="runtimes"')


def test_the_runtimes_tab_is_drawn_for_the_environment_token(secured: TestClient) -> None:
    assert "hidden" not in _tag(
        secured.get("/settings/personal", headers=HTML).text, 'data-tab="runtimes"'
    )


def test_the_runtimes_tab_is_hidden_for_a_managed_token_as_its_status_is_refused(
    secured: TestClient,
) -> None:
    made = secured.post(
        "/api/credentials/internal", json={"type": "api_access_token", "name": "ci"}
    )
    assert made.status_code == 201, made.text
    managed = {"Authorization": f"Bearer {made.json()['token']}", **HTML}
    anonymous = TestClient(secured.app)
    assert anonymous.get("/api/settings/runtimes", headers=managed).status_code == 403
    page = anonymous.get("/settings/personal", headers=managed)
    assert page.status_code == 200
    assert re.search(r"\bhidden\b", _tag(page.text, 'data-tab="runtimes"'))


# ── the lanes ────────────────────────────────────────────────────────


def test_a_collapsed_lane_is_drawn_collapsed_with_its_strip_and_its_expand_button(
    client: TestClient,
) -> None:
    client.put("/api/lanes/done", json={"collapsed": True}).raise_for_status()
    html = client.get("/").text
    done, backlog = _lane(html, "Done"), _lane(html, "Backlog")
    assert "lane--collapsed" in done.split(">", 1)[0]
    assert 'aria-expanded="false"' in _tag(done, "data-lane-collapse")
    assert "hidden" not in _tag(done, "data-lane-strip")
    assert "inert" in _tag(done, "data-lane-name")
    assert 'aria-expanded="true"' in _tag(backlog, "data-lane-collapse")
    assert re.search(r"\bhidden\b", _tag(backlog, "data-lane-strip"))


def test_the_header_is_drawn_with_the_elements_the_settings_allow_and_the_sort_mark(
    client: TestClient,
) -> None:
    client.put(
        "/api/board/lane-header",
        json={
            "default": {"count": False},
            "lanes": [{"lane": "done", "count": True, "add": False}],
        },
    ).raise_for_status()
    client.put(
        "/api/board/sort",
        json={
            "default": {"mode": "manual", "criteria": []},
            "lanes": [
                {
                    "lane": "backlog",
                    "mode": "rule",
                    "criteria": [{"key": "title", "direction": "asc"}],
                }
            ],
        },
    ).raise_for_status()
    html = client.get("/").text
    backlog, done = _lane(html, "Backlog"), _lane(html, "Done")
    assert 'data-lane-shown="sort add collapse"' in backlog and "data-lane-sorted" in backlog
    assert re.search(r"\bhidden\b", _tag(backlog, "lane__count"))
    assert "hidden" not in _tag(backlog, "data-lane-sort")
    mark = _tag(backlog, r"data-lane-sort(?![a-z])")
    assert 'aria-label="Sorted by a rule · Open sorting"' in mark, (
        "the mark has its name at first paint"
    )
    assert 'title="Sorted by a rule · Open sorting"' in mark
    assert "aria-label" not in _tag(done, r"data-lane-sort(?![a-z])"), (
        "a lane that is not sorted has none"
    )
    assert 'data-lane-shown="count sort collapse"' in done and "data-lane-sorted" not in done
    assert "hidden" not in _tag(done, "lane__count")
    assert re.search(r"\bhidden\b", _tag(done, "data-create-task"))
    assert re.search(r"\bhidden\b", _tag(done, "data-lane-sort")), "the mark only of a sorted lane"


def test_a_collapsed_lane_keeps_only_its_count_and_its_arrow(client: TestClient) -> None:
    client.put("/api/lanes/done", json={"collapsed": True}).raise_for_status()
    done = _lane(client.get("/").text, "Done")
    assert "hidden" not in _tag(done, "lane__count")
    assert "hidden" not in _tag(done, "data-lane-collapse")
    assert re.search(r"\bhidden\b", _tag(done, "data-create-task"))


# ── the combination of the two answers ───────────────────────────────


def _header(*, count: bool = True, sort: bool = True) -> LaneHeaderRead:
    shown = LaneHeaderShow(count=count, sort=sort)
    return LaneHeaderRead(
        default=LaneHeaderShow(),
        lanes=[LaneHeaderLaneRead(id="a", name="A", shown=shown)],
    )


def _sort(lane: SortRule, board: SortRule) -> SortRead:
    return SortRead(default=board, lanes=[LaneSortRead(id="a", name="A", **lane.model_dump())])


RULE = [SortCriterion(key="title")]


@pytest.mark.parametrize(
    ("lane", "board", "expected"),
    [
        (SortRule(mode="rule", criteria=RULE), SortRule(), True),
        (SortRule(mode="rule", criteria=[]), SortRule(mode="rule", criteria=RULE), False),
        (SortRule(mode="default"), SortRule(mode="rule", criteria=RULE), True),
        (SortRule(mode="default"), SortRule(mode="rule", criteria=[]), False),
        (SortRule(mode="default"), SortRule(mode="manual", criteria=RULE), False),
        (SortRule(mode="manual", criteria=RULE), SortRule(mode="rule", criteria=RULE), False),
    ],
)
def test_a_lane_is_sorted_by_its_own_rule_or_the_boards_while_it_follows_it(
    lane: SortRule, board: SortRule, expected: bool
) -> None:
    """The same rule as static/js/tasks/sort-model.js `effectiveCriteria`."""
    assert lane_paints(_header(), _sort(lane, board))["a"].sorted is expected


def test_the_paint_carries_what_the_lane_shows() -> None:
    paint = lane_paints(_header(count=False), _sort(SortRule(), SortRule()))["a"]
    assert paint.shown.count is False and paint.shown.add is True and paint.sorted is False
