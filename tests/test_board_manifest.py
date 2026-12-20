"""The board's structure facts (tasks/manifest.py, ``GET /api/board/manifest``): the counts, the strips, the hash and the cost."""

from __future__ import annotations

import re
from html import unescape

from fastapi.testclient import TestClient

from openartifact.config import Settings
from tests.board_facts_helpers import HTML, card, fold, lanes_of, seed_cards, statements

#: The most statements the manifest may run, at any number of cards.
MANIFEST_STATEMENTS = 4


def manifest(client: TestClient) -> dict:  # type: ignore[type-arg]
    reply = client.get("/api/board/manifest")
    assert reply.status_code == 200, reply.text
    return reply.json()  # type: ignore[no-any-return]


def test_visible_count_leaves_out_archived_cards_and_artifact_count_keeps_them(
    client: TestClient,
) -> None:
    first = lanes_of(client)[0]["id"]
    for n in range(3):
        card(client, f"c{n}", first)
    archived = card(client, "gone", first)
    assert client.post(f"/api/tasks/{archived['id']}/archive").status_code == 200

    lane = manifest(client)["lanes"][0]
    assert (lane["visible_count"], lane["artifact_count"], lane["deletable"]) == (3, 4, False)


def test_a_lane_with_only_archived_cards_shows_none_and_still_cannot_be_deleted(
    client: TestClient,
) -> None:
    last = lanes_of(client)[-1]["id"]
    done = card(client, "done", last)
    assert client.post(f"/api/tasks/{done['id']}/archive").status_code == 200

    lane = manifest(client)["lanes"][-1]
    assert (lane["visible_count"], lane["artifact_count"], lane["deletable"]) == (0, 1, False)


def test_the_lanes_come_in_board_order_and_only_a_folded_lane_has_a_strip(
    client: TestClient,
) -> None:
    first, second = lanes_of(client)[0]["id"], lanes_of(client)[1]["id"]
    ids = [card(client, f"c{n}", second)["id"] for n in range(3)]
    card(client, "open", first)
    fold(client, second)

    body = manifest(client)
    assert [lane["id"] for lane in body["lanes"]] == [lane["id"] for lane in lanes_of(client)]
    assert body["lanes"][0]["strip"] is None
    strip = body["lanes"][1]["strip"]
    listed = client.get(f"/api/tasks?lane={second}").json()
    assert strip == [[c["id"], c["number"]] for c in listed], (
        "the strip is the cards in board order"
    )
    assert {i for i, _ in strip} == set(ids)


def test_an_archived_card_is_not_in_a_strip(client: TestClient) -> None:
    second = lanes_of(client)[1]["id"]
    keep, drop = card(client, "keep", second), card(client, "drop", second)
    client.post(f"/api/tasks/{drop['id']}/archive")
    fold(client, second)

    assert manifest(client)["lanes"][1]["strip"] == [[keep["id"], keep["number"]]]


def test_a_card_title_edit_leaves_the_hash_alone_and_a_fact_moves_it(client: TestClient) -> None:
    first = lanes_of(client)[0]["id"]
    one = card(client, "before", first)
    before = manifest(client)["hash"]

    assert client.patch(f"/api/tasks/{one['id']}", json={"title": "after"}).status_code == 200
    assert manifest(client)["hash"] == before

    card(client, "another", first)
    assert manifest(client)["hash"] != before


def test_the_manifest_runs_at_most_four_statements_at_10_and_at_3000_cards(
    client: TestClient, migrated_settings: Settings
) -> None:
    lanes = lanes_of(client)
    fold(client, lanes[1]["id"])
    seed_cards(migrated_settings, lanes[0]["id"], 10, archived=2)
    seed_cards(migrated_settings, lanes[1]["id"], 5)
    small = statements(lambda: manifest(client))
    seed_cards(migrated_settings, lanes[0]["id"], 2000, archived=100)
    seed_cards(migrated_settings, lanes[1]["id"], 985)
    large = statements(lambda: manifest(client))

    assert len(small) <= MANIFEST_STATEMENTS, small
    assert len(large) <= MANIFEST_STATEMENTS, large
    assert len(small) == len(large), "the count does not grow with the cards"
    assert len(manifest(client)["lanes"][1]["strip"]) == 990


def test_the_page_renders_what_the_manifest_answers(client: TestClient) -> None:
    lanes = lanes_of(client)
    for n in range(3):
        card(client, f"c{n}", lanes[0]["id"])
    gone = card(client, "gone", lanes[0]["id"])
    client.post(f"/api/tasks/{gone['id']}/archive")
    for n in range(2):
        card(client, f"f{n}", lanes[1]["id"])
    fold(client, lanes[1]["id"])
    assert (
        client.put(f"/api/lanes/{lanes[-1]['id']}", json={"style": "finished"}).status_code == 200
    )

    body = manifest(client)
    assert {lane["style"] for lane in body["lanes"]} >= {"normal", "finished"}
    assert len({lane["hue"] for lane in body["lanes"]}) > 1, "the case holds more than one hue"
    html = client.get("/", headers=HTML).text
    sections = re.findall(r'<section class="lane [^>]*data-lane="([^"]+)".*?</section>', html, re.S)
    assert sections == [lane["id"] for lane in body["lanes"]], "same lanes, same order"
    assert any(lane["strip"] for lane in body["lanes"]), "the case holds a folded lane with cards"
    for lane in body["lanes"]:
        section = re.search(rf'<section[^>]*data-lane="{lane["id"]}".*?</section>', html, re.S)
        assert section
        count = re.search(r'class="lane__count"[^>]*>(\d+)<', section.group(0))
        assert count and int(count.group(1)) == lane["visible_count"]
        assert ("lane--collapsed" in section.group(0)) == lane["collapsed"]
        assert ("lane--finished" in section.group(0)) == (lane["style"] == "finished")
        assert f'data-lane-hue="{lane["hue"]}"' in section.group(0)
        name = re.search(r'data-lane-name title="([^"]*)"', section.group(0))
        assert name and unescape(name.group(1)) == lane["title"]
        drawn = [
            [task_id, int(number)]
            for task_id, number in re.findall(
                r'<li class="card-id-icon__entry" data-task-id="([^"]+)"><button[^>]*title="#(\d+)"',
                section.group(0),
            )
        ]
        assert drawn == (lane["strip"] or []), "the strip is [id, number] in board order"
    archive = re.search(r'data-archive-view data-total="(\d+)" data-page-size="(\d+)"', html)
    assert archive
    assert (int(archive.group(1)), int(archive.group(2))) == (
        body["archive"]["total"],
        body["archive"]["page_size"],
    )
    assert body["archive"]["total"] == 1


def test_the_page_draws_the_strip_of_a_folded_lane_in_board_order(client: TestClient) -> None:
    lanes = lanes_of(client)
    card(client, "open", lanes[0]["id"])
    for n in range(3):
        card(client, f"c{n}", lanes[1]["id"])
    fold(client, lanes[1]["id"])

    strip = manifest(client)["lanes"][1]["strip"]
    html = client.get("/", headers=HTML).text
    section = re.search(rf'<section[^>]*data-lane="{lanes[1]["id"]}".*?</section>', html, re.S)
    assert section
    drawn = re.findall(r'<li class="card-id-icon__entry" data-task-id="([^"]+)"', section.group(0))
    assert drawn == [i for i, _ in strip], "the icons are the manifest's strip, in its order"
    assert 'style="--id-cols: 3; --id-rows: 1"' in section.group(0)
    assert 'data-shape="' in section.group(0)
    opened = re.search(rf'<section[^>]*data-lane="{lanes[0]["id"]}".*?</section>', html, re.S)
    assert opened and "card-id-icon" not in opened.group(0), "an open lane draws no icons"
