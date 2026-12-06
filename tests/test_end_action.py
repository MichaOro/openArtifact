"""What a run asks to be done to its own card at its end is one of two words, and the words are those of the wire and the activity log."""

from __future__ import annotations

import json

import pytest

from openartifact.engine.end_actions import EndAction, EndActions


def test_the_words_of_the_end_actions_are_stable() -> None:
    assert {member.name: member.value for member in EndAction} == {
        "ARCHIVE": "archive",
        "DELETE": "delete",
    }
    assert json.dumps({"action": EndAction.ARCHIVE}) == '{"action": "archive"}'
    assert f"{EndAction.DELETE}" == "delete"
    assert EndAction("delete") is EndAction.DELETE


def test_an_entry_hands_out_the_member_whichever_way_it_was_asked_for() -> None:
    owner = EndActions()
    owner.defer("card", "run-1", EndAction.ARCHIVE)
    assert owner.deferred("card") is EndAction.ARCHIVE
    owner.defer("card", "run-1", "delete")  # a plain word is read as the member
    assert owner.deferred("card") is EndAction.DELETE
    found = owner.take("card", "run-1")
    assert found is not None and found[0] is EndAction.DELETE


def test_a_word_that_is_no_end_action_is_refused() -> None:
    owner = EndActions()
    with pytest.raises(ValueError, match="rename"):
        owner.defer("card", "run-1", "rename")
    assert owner.deferred("card") is None
