"""What a main page costs on the wire, counted, never timed (ADR-189): the gzip bytes of its HTML, of the JSON answers it reads when
it opens and of its static closure, as a client that accepts gzip receives them (ADR-188). Ceilings are in ``tests/perf_budget.json``,
section ``wire``: ``html.<page>``, ``json.<endpoint>`` and ``static.<page>``."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.agent_support import fake_llm, put_secret
from tests.perf_budget_support import PAGES, budget_problems, seed
from tests.perf_wire_support import ENDPOINTS, PAGE_JSON, measure


def test_every_page_has_its_json_listed_from_endpoints_that_exist() -> None:
    assert set(PAGE_JSON) == set(PAGES)
    assert {key for keys in PAGE_JSON.values() for key in keys} <= set(ENDPOINTS)


def test_the_gzip_bytes_of_every_page_and_of_its_json_stay_within_their_ceilings(
    perf_api: TestClient,
) -> None:
    with fake_llm() as llm:
        put_secret(perf_api)
        last = seed(perf_api, 3, llm=llm, runs=True)
    from tests.helpers import post

    ids = {
        "pipeline": last["pipeline"]["id"],
        "action": last["action"]["id"],
        "agent": post(perf_api, "/api/agents", name="Helper", draft={"user_prompt": "Hello"})["id"],
    }
    assert budget_problems("wire", measure(perf_api, ids).gzip_sizes()) == []
