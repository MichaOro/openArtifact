"""The catalogue of event types (ADR-131, addendum 22) says what the code does: the same names the event contract reads from the publish
calls, and ``browser`` exactly where the page client listens."""

from __future__ import annotations

from openartifact.distribution import build_core
from openartifact.event_catalogue import EVENTS, EVENTS_SLOT, catalogue_of
from tests.test_event_contract import SERVER_ONLY, _listened, _published


def test_the_catalogue_declares_every_name_the_server_publishes_and_nothing_else() -> None:
    published, _, _ = _published()
    declared = [e.name for e in catalogue_of(build_core())]
    assert sorted(declared) == sorted(published)
    assert len(declared) == len(set(declared))


def test_a_type_reaches_the_browser_exactly_when_the_page_client_listens_to_it() -> None:
    listened = set(_listened())
    for event in catalogue_of(build_core()):
        assert event.browser == (event.name in listened), event.name
        assert event.browser == (event.name not in SERVER_ONLY), event.name


def test_every_type_has_a_sentence_and_a_payload_and_the_numbers_go_up_by_hundreds() -> None:
    core = build_core()
    assert all(e.description and e.payload for e in EVENTS)
    orders = [c.order for c in core.contributions(EVENTS_SLOT)]
    assert orders == [100 * n for n in range(1, len(EVENTS) + 1)]
    assert {c.distribution for c in core.contributions(EVENTS_SLOT)} == {"openartifact"}
