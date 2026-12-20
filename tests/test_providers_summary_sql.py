"""The provider rows without their model tables run the same statements for 3 and for 30 providers (ADR-189), while the full list
asks the database once per provider."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.agent_support import fake_llm, put_secret
from tests.helpers import post

SUMMARY = "/api/providers?view=summary"


def _add(api: TestClient, llm_url: str, have: int, upto: int) -> None:
    for i in range(have, upto):
        post(
            api, "/api/providers", kind="openai_compatible", name=f"Provider {i}", base_url=llm_url,
            secret_name="LLM_KEY", allow_http=True, default_model="small",
        )  # fmt: skip


def test_the_summary_runs_the_same_statements_for_3_and_for_30_providers(
    perf_api: TestClient, sql_counter: Callable[[str], int]
) -> None:
    with fake_llm() as llm:
        put_secret(perf_api)
        _add(perf_api, llm.url(), 0, 3)
        few = sql_counter(SUMMARY), sql_counter("/api/providers")
        _add(perf_api, llm.url(), 3, 30)
        many = sql_counter(SUMMARY), sql_counter("/api/providers")
    assert many[0] == few[0]
    assert many[1] > few[1]  # the full list is the one that grows with the providers
    assert few[0] < few[1]
