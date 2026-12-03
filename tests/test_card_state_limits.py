"""What the list of states refuses beyond a bad name (ADR-097): a name with control characters, more states than the board holds, an order that
leaves one out or names one twice, the last state, and the same name taken at the same time."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from openartifact import database
from openartifact.tasks import states

URL = "/api/board/states"


def _names(client: TestClient) -> list[str]:
    return [s["name"] for s in client.get(URL).json()["states"]]


def test_a_name_with_a_control_character_is_refused_and_the_list_stays_as_it_was(
    client: TestClient,
) -> None:
    reply = client.post(URL, json={"name": "Bad\u0007bell"})
    assert reply.status_code == 422
    assert reply.json()["detail"] == "A state must not contain control characters."
    assert _names(client) == ["Open"]


def test_the_board_holds_at_most_fifty_states_and_the_fifty_first_is_refused(
    client: TestClient,
) -> None:
    for number in range(states.MAX_STATES - 1):  # "Open" is the first
        assert client.post(URL, json={"name": f"S{number}"}).status_code == 201
    assert len(_names(client)) == states.MAX_STATES
    reply = client.post(URL, json={"name": "One too many"})
    assert reply.status_code == 422 and reply.json()["detail"] == "There are at most 50 states."
    assert "One too many" not in _names(client)


@pytest.mark.parametrize(
    ("order", "message"),
    [
        (["Open", "Nothing"], "Unknown state 'Nothing'"),
        (["Open", "Second", "open"], 'The state "Open" is named twice.'),
        (["Open"], "Every state must be named exactly once; missing: Second."),
    ],
)
def test_an_order_names_every_state_exactly_once(
    client: TestClient, order: list[str], message: str
) -> None:
    client.post(URL, json={"name": "Second"})
    reply = client.post(f"{URL}/order", json={"states": order})
    assert reply.status_code == 422 and reply.json()["detail"] == message
    assert _names(client) == ["Open", "Second"]  # nothing moved


def test_deleting_a_state_that_is_not_there_is_a_404_and_the_free_one_goes(
    client: TestClient,
) -> None:
    client.post(URL, json={"name": "Free"})
    reply = client.delete(f"{URL}/Nothing")
    assert reply.status_code == 404 and reply.json()["detail"] == "Unknown state 'Nothing'"
    assert client.delete(f"{URL}/free").status_code == 200
    assert _names(client) == ["Open"]


def test_a_state_given_a_colour_of_its_own_without_a_hex_is_refused_in_words(
    client: TestClient,
) -> None:
    reply = client.post(URL, json={"name": "Mine", "tone": "custom"})
    assert reply.status_code == 422 and reply.json()["detail"][:1].isupper()
    assert "Mine" not in _names(client)


class _Clash:
    """A session whose commit finds the name already taken by a request made at the same time (the unique index)."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.rolled_back = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def commit(self) -> None:
        raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))

    async def rollback(self) -> None:
        self.rolled_back = True
        await self._real.rollback()


def test_the_same_name_made_at_the_same_time_is_a_refusal_not_a_crash(
    client: TestClient,
) -> None:
    async def work() -> tuple[int, str, bool]:
        async with database.new_session() as real:
            session = _Clash(real)
            with pytest.raises(
                states.StateError, match=r"^Another state is already called \"Twin\"\.$"
            ) as caught:
                await states.create_state(session, "Twin", None)  # type: ignore[arg-type]
            return caught.value.code, caught.value.message, session.rolled_back

    assert client.portal is not None
    code, message, rolled_back = client.portal.call(work)
    assert (code, message) == (422, 'Another state is already called "Twin".')
    assert rolled_back and _names(client) == ["Open"]
