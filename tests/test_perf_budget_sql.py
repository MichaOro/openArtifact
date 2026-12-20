"""SQL statements per request, counted, never timed (ADR-189): the endpoints the main pages call when they open each have a ceiling in
``tests/perf_budget.json`` (today's count of the seed below). The endpoints that do not depend on the number of rows also run
with 3 and with 30 rows and must run the same statements. The lists that still ask the database once per row (known N+1) have a ceiling
only; the slices that make them flat lower it, and a test of independence is added with each."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.agent_support import fake_llm, put_secret
from tests.perf_budget_support import CARDS, FLAT, LISTS, budget_problems, seed, seed_cards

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
    ids["lane"] = seed_cards(perf_api, 3)
    measured |= counts(sql_counter, CARDS, ids)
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


def test_the_runs_of_the_board_run_the_same_statements_for_3_and_for_12_runs(
    perf_api: TestClient, sql_counter: Callable[[str], int]
) -> None:
    """The summary view of the runs reads the state of all executions at once: it is flat in the number of runs (the full list asks
    for the stages, the steps and the execution of each run, so it is a ceiling and no test of independence)."""
    path = "/api/runs?view=board"
    seed(perf_api, 3, lists=False, runs=True)
    few = sql_counter(path)
    seed(perf_api, 12, have=3, lists=False, runs=True)
    assert len(perf_api.get(path).json()) == 12
    assert sql_counter(path) == few
    assert sql_counter("/api/runs") > few


def test_the_lists_of_cards_run_the_same_statements_for_3_and_for_30_cards(
    perf_api: TestClient, sql_counter: Callable[[str], int]
) -> None:
    """A card of the board asks the database for nothing of its own: its labels, marks, comments, progress and waits are read once for all."""
    ids = {"lane": seed_cards(perf_api, 3)}
    few = counts(sql_counter, CARDS, ids)
    seed_cards(perf_api, 30, have=3)
    many = counts(sql_counter, CARDS, ids)
    assert many == few
