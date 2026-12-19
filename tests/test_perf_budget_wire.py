"""What a main page costs on the wire, counted, never timed (ADR-189): the gzip bytes of its HTML, of the JSON answers it reads when
it opens and of its static closure, as a client that accepts gzip receives them (ADR-188). Ceilings are in ``tests/perf_budget.json``,
section ``wire``: ``html.<page>``, ``json.<endpoint>`` and ``static.<page>``."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.agent_support import fake_llm, put_secret
from tests.helpers import post
from tests.perf_budget_support import PAGES, budget_problems, seed
from tests.perf_wire_support import ENDPOINTS, PAGE_JSON, measure


def test_every_page_has_its_json_listed_from_endpoints_that_exist() -> None:
    assert set(PAGE_JSON) == set(PAGES)
    assert {key for keys in PAGE_JSON.values() for key in keys} <= set(ENDPOINTS)


JS = Path(__file__).resolve().parents[1] / "openartifact" / "static" / "js"


def test_the_json_of_the_board_and_of_the_executions_page_is_what_their_scripts_fetch() -> None:
    """The mapping is pinned to the fetches in the scripts: the board reads ``/api/runs?view=board`` on every open (the summary view), the executions page reads
    ``/api/executions`` and never ``/api/runs``."""
    assert 'request("/api/runs?view=board")' in (JS / "tasks" / "api.js").read_text()
    assert "listRuns()" in (JS / "tasks" / "main.js").read_text()
    assert "runs-board" in PAGE_JSON["board"] and "runs" not in PAGE_JSON["board"]
    assert "/api/executions?" in (JS / "executions" / "api.js").read_text()
    assert not list((JS / "executions").rglob("*.js")) or all(
        "/api/runs" not in path.read_text() for path in (JS / "executions").rglob("*.js")
    )
    assert "executions" in PAGE_JSON["executions"] and "runs" not in PAGE_JSON["executions"]


def test_the_gzip_bytes_of_every_page_and_of_its_json_stay_within_their_ceilings(
    perf_api: TestClient,
) -> None:
    with fake_llm() as llm:
        put_secret(perf_api)
        last = seed(perf_api, 3, llm=llm, runs=True)
    ids = {
        "pipeline": last["pipeline"]["id"],
        "action": last["action"]["id"],
        "agent": post(perf_api, "/api/agents", name="Helper", draft={"user_prompt": "Hello"})["id"],
    }
    assert budget_problems("wire", measure(perf_api, ids).gzip_sizes()) == []
