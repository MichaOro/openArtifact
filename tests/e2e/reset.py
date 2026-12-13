"""The reset of the shared server between two browser tests (the ``api`` fixture of ``conftest.py``).

The reset is a list of steps, each of them a few API calls that bring one part of the board back to what a new server starts with
(runs stopped and cards deleted, artifact fields, the personal settings, the lanes, the card states and labels, pipelines, actions,
guards and agents). Every step is cheap on a part that is already clean and costs a round trip, and a test usually leaves one or two
parts dirty (the cards) and the others as they were, so a step runs only when its tables of the server's own database changed since the
reset before: the database file is read (read only) before the steps and again after them. A step whose tables are byte for byte what
the last complete reset left is skipped, because it would send the same answers to the same state; a step for tables that differ runs
exactly as before, and the first reset of a server (nothing known) runs every step.

``STEP_TABLES`` names the tables of each step with a margin (the tables the step's calls write, and the ones that refer to them): a table
too many only costs a step that was not needed, a table too few would skip a step that was. ``tests/e2e/test_api_reset.py`` makes every
part dirty on its own and checks that the reset cleans it.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import httpx

from tests.e2e.helpers import LANE_IDS

DEFAULT_LANES = (("backlog", "Backlog"), ("in_progress", "In Progress"), ("done", "Done"))

#: The tables a card owns: the card, what hangs on it (comments, activity, labels, runs and their results, the queue, the files).
_CARD_TABLES = (
    "tasks",
    "task_activity",
    "task_comments",
    "task_labels",
    "task_number_seq",
    "create_requests",
    "execution_queue",
    "executions",
    "pipeline_runs",
    "run_stages",
    "run_node_results",
    "run_agent_turns",
    "run_files",
    "workbench_files",
)

#: The tables of each step (see the module doc). ``app_settings`` holds the card rules, the personal settings, the sort rules, the
#: header settings and the title of the card state; the lanes' own settings are in ``lanes``.
STEP_TABLES: dict[str, tuple[str, ...]] = {
    "rules": ("app_settings", "lanes"),
    "cards": _CARD_TABLES,
    "artifact_fields": ("artifact_fields",),
    "settings": ("app_settings",),
    "lanes": ("lanes", "app_settings"),
    "states": ("card_states", "app_settings"),
    "labels": ("card_labels", "task_labels", "app_settings"),
    "graphs": (
        "graphs",
        "graph_versions",
        "graph_nodes",
        "graph_edges",
        "definition_changes",
        "guard_attachments",
    ),
    "guards": (
        "guard_definitions",
        "guard_versions",
        "guard_attachments",
        "definition_changes",
    ),
    "agents": ("agents", "agent_versions", "definition_changes"),
    "page_tags": ("page_tags", "page_tag_links"),
}
_ALL_TABLES = tuple(sorted({table for tables in STEP_TABLES.values() for table in tables}))

Fingerprint = dict[str, str]


def fingerprint(database: Path) -> Fingerprint:
    """A hash of the content of each table of ``STEP_TABLES`` (read only; the server may write at the same time, the file is in WAL mode)."""
    conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=20)
    try:
        conn.execute("BEGIN")  # one snapshot for all tables
        found: Fingerprint = {}
        for table in _ALL_TABLES:
            digest = hashlib.sha1()
            for row in conn.execute(f'SELECT * FROM "{table}"'):
                digest.update(repr(row).encode())
            found[table] = digest.hexdigest()
        return found
    finally:
        conn.close()


def _reset_lanes(client: httpx.Client) -> None:
    """Delete the lanes a test added, restore deleted default lanes (at the end), their titles and the normal style.

    The default lanes are known by their ids (``LANE_IDS``: the handle a test uses, the key they were made from -> the id): a lane is a lane of
    its id and its title only (ADR-090, addendum 2), the key is in no answer."""
    lanes = client.get("/api/lanes").json()
    if not LANE_IDS:  # the server of the session starts with the three defaults, in this order
        LANE_IDS.update(
            {key: lane["id"] for (key, _), lane in zip(DEFAULT_LANES, lanes, strict=True)}
        )
    for lane in lanes:
        if lane["id"] not in LANE_IDS.values():
            client.delete(f"/api/lanes/{lane['id']}").raise_for_status()
    for key, title in DEFAULT_LANES:
        if LANE_IDS[key] not in {lane["id"] for lane in client.get("/api/lanes").json()}:
            made = client.post("/api/lanes", json={"title": title}).json()
            LANE_IDS[key] = next(lane["id"] for lane in made if lane["title"] == title)
    lanes = client.get("/api/lanes").json()
    for lane in lanes:
        if lane["style"] != "normal":
            client.put(f"/api/lanes/{lane['id']}", json={"style": "normal"}).raise_for_status()
        # a lane folded to a strip (ADR-115) is kept on the server: the next test would start with it
        if lane.get("collapsed"):
            client.put(f"/api/lanes/{lane['id']}", json={"collapsed": False}).raise_for_status()
    wanted = [(LANE_IDS[key], title) for key, title in DEFAULT_LANES]
    if [(lane["id"], lane["title"]) for lane in lanes] != wanted:
        for key, _ in DEFAULT_LANES:  # through temporary titles: the defaults may be swapped
            client.put(f"/api/lanes/{LANE_IDS[key]}", json={"title": f"~{key}"}).raise_for_status()
        for key, title in DEFAULT_LANES:
            client.put(f"/api/lanes/{LANE_IDS[key]}", json={"title": title}).raise_for_status()
    # the order too (a test may have moved a lane, ADR-092): the three defaults first, in their order
    ids_now = [lane["id"] for lane in client.get("/api/lanes").json()]
    if ids_now != [LANE_IDS[key] for key, _ in DEFAULT_LANES]:
        client.post(
            "/api/lanes/order", json={"lanes": [LANE_IDS[key] for key, _ in DEFAULT_LANES]}
        ).raise_for_status()


def _reset_states(client: httpx.Client) -> None:
    """The card state (ADR-097) back to what a board starts with: one value, ``Open``, and the title ``Status`` (the cards and the rules
    that used the other values are gone by now)."""
    listed = client.get("/api/board/states").json()
    default = next(state for state in listed["states"] if state["is_default"])
    for state in listed["states"]:
        if state["id"] != default["id"]:
            client.delete(f"/api/board/states/{state['id']}").raise_for_status()
    if default["name"] != "Open" or default["tone"] != "neutral" or default["show_on_card"]:
        client.put(
            f"/api/board/states/{default['id']}",
            json={"name": "Open", "tone": "neutral", "show_on_card": False},
        ).raise_for_status()
    if listed["title"] != "Status":
        client.put("/api/board/states/title", json={"title": "Status"}).raise_for_status()


def _reset_labels(client: httpx.Client) -> None:
    """The card labels (ADR-098) back to what a board starts with: none (the cards and the rules that used them are gone by now)."""
    for label in client.get("/api/board/labels").json()["labels"]:
        client.delete(
            f"/api/board/labels/{label['id']}", params={"confirm": "true"}
        ).raise_for_status()


def _reset_rules(client: httpx.Client) -> None:
    # the card rules (ADR-071) first: they mark cards, and a rule that archives or deletes would act on what is left
    client.put("/api/board/rules", json={"rules": []}).raise_for_status()
    for lane in client.get("/api/lanes").json():
        client.put(f"/api/lanes/{lane['id']}/rules", json={"rules": []}).raise_for_status()


def _reset_cards(client: httpx.Client) -> None:
    for task in client.get("/api/tasks", params={"archived": "include"}).json():
        if task.get("archived_at"):
            client.post(
                f"/api/tasks/{task['id']}/unarchive"
            ).raise_for_status()  # an archived card is read-only
        client.post(f"/api/tasks/{task['id']}/run/stop")  # 409 when nothing runs
        assert (
            client.delete(f"/api/tasks/{task['id']}").status_code == 204
        )  # a card's pin (ADR-108) goes with the card


def _reset_artifact_fields(client: httpx.Client) -> None:
    client.put("/api/artifact-fields", json={"fields": []}).raise_for_status()


def _reset_settings(client: httpx.Client) -> None:
    client.put(
        "/api/settings/personal",
        json={
            "board_view": "classic",
            "board_groups_open": "closed",
            "max_parallel_executions": None,
        },
    ).raise_for_status()  # a test may have switched the view (ADR-095) or set the limit (ADR-100)
    client.put(
        "/api/board/sort", json={"default": {"mode": "manual", "criteria": []}, "lanes": []}
    ).raise_for_status()  # the sort rules (ADR-107): no lane is sorted
    client.put(
        "/api/board/lane-header", json={"default": {}, "lanes": []}
    ).raise_for_status()  # what the lane headers show (ADR-115): everything, as before


def _reset_graphs(client: httpx.Client) -> None:
    for path in ("/api/pipelines", "/api/actions"):
        for graph in client.get(path).json():
            assert client.delete(f"{path}/{graph['id']}").status_code == 204


def _reset_guards(client: httpx.Client) -> None:
    for guard in client.get("/api/guards").json():  # their attachments went with the pipelines
        assert client.delete(f"/api/guards/{guard['id']}").status_code == 204


def _reset_agents(client: httpx.Client) -> None:
    # agents last: one is refused while an agent node refers to it, and the actions are gone now. Several files
    # create an agent of the same name, which a test after them in the same worker could not create again (409).
    for agent in client.get("/api/agents").json():
        assert client.delete(f"/api/agents/{agent['id']}").status_code == 204


def _reset_page_tags(client: httpx.Client) -> None:
    """The tags of the four management pages (ADR-176) back to none: two tests that make the same tag on a page would meet a 409. Last: the
    elements are gone by now, so no tag is carried any more (``confirm`` for the case that one still is)."""
    for page in ("agents", "guards", "pipelines", "actions"):
        for tag in client.get(f"/api/tags/{page}").json()["tags"]:
            client.delete(
                f"/api/tags/{page}/{tag['id']}", params={"confirm": "true"}
            ).raise_for_status()


#: The steps in the order they run (the order is the one of the reset before the steps were told apart).
_STEPS = (
    ("rules", _reset_rules),
    ("cards", _reset_cards),
    ("artifact_fields", _reset_artifact_fields),
    ("settings", _reset_settings),
    ("lanes", _reset_lanes),
    ("states", _reset_states),
    ("labels", _reset_labels),
    ("graphs", _reset_graphs),
    ("guards", _reset_guards),
    ("agents", _reset_agents),
    ("page_tags", _reset_page_tags),
)


def reset_server(
    client: httpx.Client, database: Path, clean: Fingerprint | None
) -> tuple[Fingerprint, list[str]]:
    """Bring the server behind ``client`` back to what a new one starts with.

    ``clean`` is what ``fingerprint`` returned after the last complete reset of this server (``None``: not known, every step runs).
    Returns the fingerprint of the state this reset left, and the names of the steps it ran."""
    now = fingerprint(database) if clean is not None else None
    ran: list[str] = []
    for name, step in _STEPS:
        if (
            clean is not None
            and now is not None
            and all(now[table] == clean[table] for table in STEP_TABLES[name])
        ):
            continue
        step(client)
        ran.append(name)
    if clean is not None and not ran:
        return (
            clean,
            ran,
        )  # nothing ran: every table is what the last complete reset left, which is its fingerprint
    return fingerprint(database), ran
