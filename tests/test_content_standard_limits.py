"""The standard length of a content string (``BODY_MAX_LENGTH``, 100,000 characters, ADR-142) holds where the run keeps, carries or reads content.

The owner's rule of 2026-12-12: every string that holds content may be 100,000 characters; no lower limit anywhere, so nobody needs a workaround and nobody loses
quality. What does not fit a bounded budget is kept whole elsewhere or restored whole, never cut and never lost silently. One test for each limit that the audit of
that day found below the standard (ADR-142, addendum 2026-12-12); ``tests/test_content_standard_carrying.py`` has the carrying of results by a question or a
handover.

The standard is the least of a setting since card #632 (ADR-178, addendum 3: *Settings > Personal > Execution, Content length*): the places that hold a
whole text walk the standard length and a raised one (:data:`LENGTHS`), each with the bound that follows from the length in effect.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import context
from openartifact.engine import limits as size_limits
from openartifact.engine.context import (
    CARD_LIMIT_BYTES,
    CONTEXT_LIMIT_BYTES,
    REMOVED_OUTPUT,
    NodeIndex,
    RunContext,
    RunView,
    check_card,
)
from openartifact.engine.limits import RunLimits
from openartifact.engine.results import NodeResult
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import post, wait_for_run
from tests.test_run_context import (
    _code,
    _detail,
    _start,
    _use_chain,
    ctx_client,
    make_client,
)

__all__ = ["ctx_client", "make_client"]

#: A German text (two bytes for most of its letters) of exactly the standard length: over 100 KiB as UTF-8, over the old bound of a run's card (40 KiB).
GERMAN = ("Größe: Übergabe der Prüfung für Änderungen, schön und süß. " * 2000)[
    : BODY_MAX_LENGTH - 1
] + "."


#: The standard length and a raised one (``content_max_chars`` 150,000): every place below holds a whole text of either.
LENGTHS = pytest.mark.parametrize("length", [BODY_MAX_LENGTH, 150_000], ids=["standard", "raised"])


def _german(length: int) -> str:
    """A German text of exactly ``length`` characters (:data:`GERMAN` at the standard length)."""
    return ("Größe: Übergabe der Prüfung für Änderungen, schön und süß. " * 3000)[
        : length - 1
    ] + "."


def _card(body: str = GERMAN, **fields: Any) -> dict[str, Any]:
    return {"id": "1", "number": 1, "title": "T" * 255, "body": body, **fields}


# ── the card of a run ────────────────────────────────────────────────


@LENGTHS
def test_a_card_with_the_longest_body_in_any_script_is_runnable(length: int) -> None:
    """A body of 100,000 characters of the widest letters (four bytes each) with a title of 255 characters and the field values the application allows (4 KiB) is no
    reason to refuse a run: the app lets a person save it, so it runs. At a raised content length the card of a run grows with it."""
    assert len(GERMAN) == BODY_MAX_LENGTH and len(GERMAN.encode()) > 100 * 1024
    with size_limits.frozen(RunLimits(content_max_chars=length)):
        check_card(_card(_german(length)))
        widest = "\U0001d56c" * length  # four bytes in UTF-8
        assert len(widest.encode()) == 4 * length
        check_card(_card(widest, notes="n" * 4096))
        assert len(widest.encode()) * 5 <= size_limits.current().card_bytes, (
            "room for the references of the body resolved into it"
        )
    assert RunLimits().card_bytes == CARD_LIMIT_BYTES, "at the standard the bound is the constant"


@LENGTHS
def test_a_card_beyond_the_bound_is_still_refused_with_its_size_and_never_cut(length: int) -> None:
    most = RunLimits(content_max_chars=length).card_bytes
    with (
        size_limits.frozen(RunLimits(content_max_chars=length)),
        pytest.raises(
            context.ContextError,
            match=rf"^The artifact is too large to run: .* take \d+ KiB and a run holds {most // 1024} KiB",
        ),
    ):
        check_card(_card("x" * (most + 1)))
    assert RunLimits().card_bytes // 1024 == 2048


def test_a_long_card_does_not_push_the_results_of_the_nodes_out_of_the_context() -> None:
    """The card is held whole beside the results and does not count against the 64 KiB of the context: with it counted, every result would lose its output, its data
    and then the entry as soon as the next node ran."""
    run = RunContext.initial(_card())
    for name in ("First", "Second", "Third"):
        run.record(
            {"id": name.lower(), "name": name, "kind": "code"},
            NodeResult("pass", output=f"{name} output", data={"k": name}),
            "pass",
        )
    assert [e["output"] for e in run.nodes.values()] == [
        "First output",
        "Second output",
        "Third output",
    ]
    assert all(e["data"] is not None for e in run.nodes.values())
    assert REMOVED_OUTPUT not in run.dumps()
    assert len(run.dumps().encode()) > CONTEXT_LIMIT_BYTES, (
        "the context as stored is larger than its budget: the card is not in the budget"
    )
    assert run.card["body"] == GERMAN, "and the card is whole"


@LENGTHS
def test_the_whole_card_body_is_read_through_a_field_that_refers_to_it(length: int) -> None:
    """``${card.text}`` holds the whole body, and a field that refers to another field is resolved through: the 64 KiB bound of that resolving was a lower limit for a
    body; it is the bound of the card now."""
    card = _card(f"{_german(length)}\n${{card.title}}")
    view = RunView(RunContext.initial(card), NodeIndex())
    with size_limits.frozen(RunLimits(content_max_chars=length)):
        text = view.render("${card.text}")
    assert text.endswith("T" * 255) and len(text) > length


@LENGTHS
def test_a_run_of_a_card_with_the_longest_body_runs_and_keeps_every_result(
    ctx_client: TestClient, length: int
) -> None:
    """The whole way: the card is saved (the API takes 100,000 characters, or the length the user set), the run starts, the nodes read it and each result stays in
    the stored context."""
    if length != BODY_MAX_LENGTH:
        raised = ctx_client.put("/api/settings/run-limits", json={"content_max_chars": length})
        assert raised.status_code == 200, raised.text
    body = _german(length)
    pipeline, _, _ = _use_chain(
        ctx_client,
        ("code", "One", _code("printf one")),
        ("code", "Two", _code("printf two")),
        ("code", "Three", _code("printf three")),
    )
    task = post(ctx_client, "/api/tasks", title="Long", body=body, status="backlog")
    _start(ctx_client, pipeline, task)
    wait_for_run(ctx_client, task, "done")
    stored = _detail(ctx_client, task)["context"]
    assert stored["card"]["body"] == body and len(body) == length
    assert {k: v["output"] for k, v in stored["nodes"].items()} == {
        "One": "one",
        "Two": "two",
        "Three": "three",
    }
