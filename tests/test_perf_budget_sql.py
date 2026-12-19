"""SQL statements per request, counted, never timed (ADR-189): the endpoints the main pages call when they open each have a ceiling in
``tests/perf_budget.json`` (today's count of the seed below). The endpoints that do not depend on the number of rows also run
with 3 and with 30 rows and must run the same statements. The lists that still ask the database once per row (known N+1) have a ceiling
only; the slices that make them flat lower it, and a test of independence is added with each."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.agent_support import fake_llm, put_secret
from tests.perf_budget_support import budget_problems, seed

#: What the main pages call when they open. ``{pipeline}`` and ``{action}`` are the ids of the seed.
BOARD = {
    "tasks": "/api/tasks?body=preview",
    "lanes": "/api/lanes",
    "board-labels": "/api/board/labels",
    "board-lane-header": "/api/board/lane-header",
    "board-rules": "/api/board/rules",
    "board-rule-deletions": "/api/board/rules/deletions",
    "board-sort": "/api/board/sort",
    "board-states": "/api/board/states",
}
EDITOR = {
    "pipeline": "/api/pipelines/{pipeline}",
    "action-contract": "/api/actions/{action}/contract",
    "node-types": "/api/node-types",
}
SETTINGS = {
    "settings-assistant": "/api/settings/assistant",
    "settings-personal": "/api/settings/personal",
    "settings-retention": "/api/settings/retention",
    "settings-run-limits": "/api/settings/run-limits",
    "settings-runtimes": "/api/settings/runtimes",
    "settings-stop": "/api/settings/stop",
    "settings-storage": "/api/settings/storage",
}
#: Independent of the number of rows today: each runs the same statements for 3 and for 30 rows.
FLAT = {**BOARD, **EDITOR, **SETTINGS}
#: Known N+1 or not yet shown to be flat (the baseline names runs, the graph lists and the lists of providers, agents and credentials;
#: the assistant's options ask once per provider): a ceiling, no test of independence.
LISTS = {
    "runs": "/api/runs",
    "actions": "/api/actions",
    "pipelines": "/api/pipelines",
    "agents": "/api/agents",
    "providers": "/api/providers",
    "credentials": "/api/credentials",
    "settings-assistant-options": "/api/settings/assistant/options",
}


#: The status answers the server cache keeps for 30 seconds (ADR-192): the call after the one in ``FLAT`` runs no statement at all.
WARM = {
    "settings-storage-warm": "/api/settings/storage",
}


def counts(sql: Callable[[str], int], paths: dict[str, str], ids: dict[str, str]) -> dict[str, int]:
    return {key: sql(path.format(**ids)) for key, path in paths.items()}


def test_the_endpoints_of_the_main_pages_stay_within_their_statement_ceilings(
    perf_api: TestClient, sql_counter: Callable[[str], int]
) -> None:
    with fake_llm() as llm:
        put_secret(perf_api)
        last = seed(perf_api, 3, llm=llm, runs=True)
    ids = {"pipeline": last["pipeline"]["id"], "action": last["action"]["id"]}
    measured = counts(sql_counter, {**FLAT, **LISTS}, ids)
    measured |= counts(
        sql_counter, WARM, ids
    )  # after the cold calls above: the cache holds the answers now
    assert budget_problems("sql", measured) == []


def test_the_flat_endpoints_run_the_same_statements_for_3_and_for_30_rows(
    perf_api: TestClient, sql_counter: Callable[[str], int]
) -> None:
    seed(perf_api, 3, lists=False)
    ids = {
        "pipeline": perf_api.get("/api/pipelines").json()[0]["id"],
        "action": perf_api.get("/api/actions").json()[0]["id"],
    }
    few = counts(sql_counter, FLAT, ids)
    seed(perf_api, 30, have=3, lists=False)
    # the status answers are kept for a while (ADR-192, 5.1): the second reading would run no statement at all, so the loads are measured
    for namespace in ("settings.storage", "settings.runtimes.tools"):
        perf_api.app.state.cache.clear(namespace)  # type: ignore[attr-defined]
    many = counts(sql_counter, FLAT, ids)
    assert many == few
