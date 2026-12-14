"""The interfaces a provider offers (ADR-184, section 5.1): the vocabulary and the one place that reads and writes the column.

A provider is one record; it may speak more than one dialect. ``openai_chat`` is the one every provider has: its own address
(``base_url``, ending in ``/v1``, the path appended is ``/chat/completions``), so it is *implied* and never stored. The owner states
more in ``llm_providers.interfaces``, a JSON text ``{name: {"base_url": ..., "key_header": ...}}``; the first one is
``anthropic_messages``, the address ``ANTHROPIC_BASE_URL`` would take (without ``/v1``, the path appended is ``/v1/messages``). The
names are the list :data:`NAMES`; a later one (the OpenAI Responses interface) adds a name here and an adapter elsewhere, the model of
the record does not change.

``key_header`` says how the key goes to that address: ``bearer`` (``Authorization: Bearer``) or ``x-api-key``.

Nothing here talks to a provider or a database: the connection test is ``agents/providers.py``, the request is ``agents/client.py``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal, get_args

OPENAI_CHAT = "openai_chat"
ANTHROPIC_MESSAGES = "anthropic_messages"
#: The vocabulary: every interface a provider can state, in a fixed order.
NAMES = (OPENAI_CHAT, ANTHROPIC_MESSAGES)
#: The ones the owner fills in. ``openai_chat`` is not among them: it is the provider's own address.
SETTABLE = (ANTHROPIC_MESSAGES,)
#: What an interface is called in a sentence a person reads.
LABELS = {OPENAI_CHAT: "OpenAI Chat", ANTHROPIC_MESSAGES: "Anthropic Messages"}

KeyHeader = Literal["bearer", "x-api-key"]
#: How the key goes to an interface's address, in a fixed order (the first is the default).
KEY_HEADERS: tuple[str, ...] = get_args(KeyHeader)
BEARER, X_API_KEY = KEY_HEADERS

Interfaces = dict[str, dict[str, str]]


def derive_messages_base(base_url: str) -> str:
    """The address the Anthropic Messages interface would have at a provider's own address: the base without a trailing ``/v1/messages`` or ``/v1``
    (the path ``/v1/messages`` is added to it). The same rule as the dialog's suggestion (``provider-interfaces.js``)."""
    address = base_url.strip().rstrip("/")
    for tail in ("/v1/messages", "/v1"):
        if address.lower().endswith(tail):
            return address[: -len(tail)]
    return address


def other_key_header(header: str) -> str:
    """The key form that is not ``header`` (what a refused key may be expected in)."""
    return X_API_KEY if header == BEARER else BEARER


def loads(text: str | None) -> Interfaces:
    """The entries stored in the column, as ``{name: {"base_url", "key_header"}}``.

    Never raises: a text that is not a mapping, a name that is not one the owner fills in and an entry without an address are left out,
    so a hand-edited or older value cannot break a page or a run (``{}`` is what a provider of before the column has).
    """
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    found: Interfaces = {}
    if not isinstance(data, dict):
        return found
    for name in SETTABLE:
        entry = data.get(name)
        if not isinstance(entry, dict):
            continue
        address = entry.get("base_url")
        if not isinstance(address, str) or not address.strip():
            continue
        header = entry.get("key_header")
        found[name] = {
            "base_url": address.strip(),
            "key_header": header if header in KEY_HEADERS else BEARER,
        }
    return found


def dumps(entries: Mapping[str, Mapping[str, Any]]) -> str:
    """The column's text for ``entries``: only the names the owner fills in, each with an address and a key form, in the order of
    :data:`NAMES`."""
    return json.dumps(
        {
            name: {
                "base_url": str(entries[name]["base_url"]),
                "key_header": str(entries[name].get("key_header") or BEARER),
            }
            for name in SETTABLE
            if name in entries
        },
        ensure_ascii=False,
    )


def effective(base_url: str, stored: Mapping[str, Mapping[str, str]]) -> Interfaces:
    """Every interface a provider offers: its own address as ``openai_chat`` (bearer, as every OpenAI-compatible endpoint takes
    the key) and the stored ones. What a run reads (``agents/resolve.py``)."""
    found: Interfaces = {OPENAI_CHAT: {"base_url": base_url, "key_header": BEARER}}
    found.update({name: dict(entry) for name, entry in stored.items()})
    return found
