"""What a dry run says a skipped node would have done (ADR-086) for the nodes that write, in the words the step shows, and how a node's mock stands
in for a run (ADR-087). The whole dry run through the engine is in ``test_dry_run.py``; here the wording and the refusals of each node kind."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView
from openartifact.engine.dry_run import SHOWN_CHARS, has_mock, mocked, skipped, would_have


def _view() -> RunView:
    context = RunContext({"card": {"title": "Fix the login", "number": 12, "id": "t1"}})
    return RunView(context, NodeIndex(), "t1", "exec-now")


def _said(kind: str, **config: Any) -> str:
    return would_have({"kind": kind, "config": config}, _view())


# ── artifact operations ──────────────────────────────────────────────


def test_an_update_of_the_own_card_lists_its_changes_with_the_references_worked_out() -> None:
    changes = [
        {"change": "title", "value": "${card.title} (done)"},
        {"change": "field", "field": "size", "value": "3"},
        {"change": "archive"},
    ]
    assert _said("artifact", operation="Update artifact", changes=changes) == (
        "changed the artifact of this run: set title Fix the login (done); "
        "set field size = 3; archive"
    )


def test_a_create_and_an_update_of_another_card_say_which_card_and_what() -> None:
    created = _said(
        "artifact", operation="Create artifact", changes=[{"change": "title", "value": "T"}]
    )
    assert created == "created an artifact: set title T"
    other = _said(
        "artifact",
        operation="Update artifact",
        target="Another artifact",
        target_card="#7",
        changes=[{"change": "state", "value": "Ready"}],
    )
    assert other == "changed artifact #7: set state Ready"


def test_an_archive_and_a_delete_say_what_they_would_have_done_and_a_delete_needs_its_switch() -> (
    None
):
    assert _said("artifact", operation="Archive artifact") == "archived the artifact of this run"
    assert (
        _said("artifact", operation="Archive artifact", target="Another artifact", target_card="9")
        == "archived artifact #9"
    )
    assert (
        _said("artifact", operation="Delete artifact", allow_delete=True)
        == "deleted the artifact of this run when the run ends"
    )
    with pytest.raises(ContextError, match=r"^Deleting is off: switch on Allow deleting"):
        _said("artifact", operation="Delete artifact")


@pytest.mark.parametrize(
    ("config", "message"),
    [
        (
            {"operation": "Archive artifact", "target": "Another artifact", "target_card": " "},
            r"^Name the other card by its number$",
        ),
        (
            {"operation": "Archive artifact", "target": "Another artifact", "target_card": "abc"},
            r"^'abc' is not the number of a card$",
        ),
        (
            {
                "operation": "Update artifact",
                "changes": [{"change": "title", "value": "${card.nope}"}],
            },
            r"nope",
        ),
        ({"operation": "Update artifact", "changes": "title"}, r"^Changes must be a list$"),
        ({"operation": "Update artifact", "changes": []}, r"^There is no change in the list$"),
        (
            {"operation": "Create artifact", "changes": [{"change": "state", "value": "Ready"}]},
            r"^A new card needs 'Set title' in the list$",
        ),
    ],
)
def test_a_list_that_could_not_be_done_fails_the_step_like_the_real_run(
    config: dict[str, Any], message: str
) -> None:
    with pytest.raises(ContextError, match=message):
        _said("artifact", **config)


def test_the_comments_a_node_would_add_or_ask_are_told_with_their_text() -> None:
    assert _said("artifact", operation="Add comment", text="${card.title}") == (
        "added this comment to the artifact: Fix the login"
    )
    assert _said("artifact", operation="Ask the user", text="Which one?") == (
        "asked the user this question on the artifact (and the run would have ended there): Which one?"
    )
    assert _said("artifact", operation="Ask yes or no", text="Ship it?") == (
        "asked the user this yes or no question on the artifact (and the run would have ended there): Ship it?"
    )


# ── the other nodes that write ───────────────────────────────────────


def test_a_workbench_node_says_which_file_it_would_have_kept_replaced_or_removed() -> None:
    assert _said("workbench", operation="Remove", file_name=" a.md ") == (
        "removed the file 'a.md' from the Workbench of this card"
    )
    assert _said("workbench", operation="Save", file_name="a.md", source="ünï") == (
        "kept the file 'a.md' of 5 bytes in the Workbench of this card (under a new name if it is taken)"
    )
    assert _said("workbench", operation="Save", file_name="a.md", source="x", overwrite=True) == (
        "replaced the file 'a.md' of 1 bytes in the Workbench of this card"
    )


def test_an_http_node_says_the_call_and_the_size_of_its_body_and_refuses_a_bad_address_placement() -> (
    None
):
    assert _said("http", method="POST", url="https://x.test/${card.id}", body="12345") == (
        "sent POST https://x.test/t1 with a body of 5 characters"
    )
    assert _said("http", url="https://x.test") == "sent GET https://x.test"
    with pytest.raises(ContextError, match=r"not in the scheme or the host of the address$"):
        _said("http", url="https://${card.id}.test/")


def test_a_github_node_says_its_operation_the_repository_the_number_and_what_it_would_have_said() -> (
    None
):
    assert (
        _said(
            "github",
            operation="Add comment",
            repository="octo/repo",
            number="${card.number}",
            comment="Looks good",
        )
        == "run the GitHub operation 'Add comment' on octo/repo #12: Looks good"
    )
    # the first of comment, title, body and commit message that has a text
    assert _said("github", operation="Create issue", repository="o/r", title="A bug", body="b") == (
        "run the GitHub operation 'Create issue' on o/r: A bug"
    )
    assert _said("github") == "run the GitHub operation 'Get repository'"


def test_a_postgres_node_counts_its_parameters_and_shows_the_first_statement() -> None:
    assert _said("postgres", values="a\n\n b \n", query="  UPDATE t SET x = $1\nWHERE y = $2") == (
        "run this statement with 2 parameter(s) that is allowed to change data: UPDATE t SET x = $1"
    )
    assert _said("postgres").endswith("(no statement)")


def test_a_code_node_counts_the_lines_of_its_script_and_an_unknown_node_is_named() -> None:
    assert _said("code", language="python", code="a = 1\n\nb = 2\n") == (
        "run the python script of 2 line(s)"
    )
    assert _said("code") == "run the sh script of 0 line(s)"
    assert would_have({"kind": "other", "name": "My node"}, _view()) == "run the node 'My node'"
    assert would_have({"kind": "other", "label": "Lbl"}, _view()) == "run the node 'Lbl'"
    assert would_have({"kind": "other"}, _view()) == "run the node 'other'"


def test_a_long_text_in_a_step_is_cut_with_an_ellipsis() -> None:
    said = _said("artifact", operation="Add comment", text="word " * 200)
    text = said.removeprefix("added this comment to the artifact: ")
    assert len(text) == SHOWN_CHARS and text.endswith("…")


# ── the step of a skipped node and of a mocked node ──────────────────


async def test_a_skipped_node_passes_and_says_what_it_would_have_done() -> None:
    node = {"kind": "artifact", "config": {"operation": "Add comment", "text": "Hi"}}
    result = await skipped(node, None, _view())
    assert result.outcome == "pass"
    assert result.reason == "Dry run: would have added this comment to the artifact: Hi"
    assert result.data == {"dry_run": True, "would_have": "added this comment to the artifact: Hi"}


async def test_a_skipped_node_whose_inputs_cannot_be_worked_out_fails_as_the_real_run_would() -> (
    None
):
    node = {"kind": "artifact", "config": {"operation": "Delete artifact"}}
    result = await skipped(node, None, _view())
    assert result.outcome == "fail" and result.error_kind == "invalid_input"
    assert result.reason is not None and result.reason.startswith("Deleting is off")


def test_only_an_enabled_mock_stands_in_for_a_node() -> None:
    assert has_mock({"mock": {"enabled": True}}) is True
    assert not has_mock({"mock": {"enabled": False}})
    assert not has_mock({"mock": {"outcome": "pass"}})
    assert not has_mock({"mock": "yes"}) and not has_mock({})


async def test_a_mock_is_handed_over_as_the_result_with_its_mark_and_a_failure_has_a_reason() -> (
    None
):
    result = await mocked({"mock": {"outcome": "pass", "output": "fake", "data": {"n": 1}}}, None)
    assert (result.outcome, result.output, result.data) == ("pass", "fake", {"n": 1, "mock": True})
    failing = await mocked({"mock": {"outcome": "fail", "error_kind": "not a kind"}}, None)
    assert (
        failing.outcome == "fail" and failing.reason == "Mock data: the stored result is a failure"
    )
    assert failing.error_kind == "unknown"  # a kind that is none is the kind 'unknown'
