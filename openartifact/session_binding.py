"""The page binding (ADR-194): which browser session and which person a page was written for.

A page of a signed-in browser carries ``<meta name="oa-binding" content="...">``. The value is bound to the browser session (its row id) and
the acting person, with an HMAC under the application's secret key, so it is one-way, changes with every sign-in and is no credential. The
``pageshow`` guard (``static/js/theme.js``) sends the page's value in the header ``X-OA-Binding`` to ``GET /api/session``; the server answers
whether it belongs to the session and person of the request now. Neither the unmasked value nor a session id is ever in a page, a URL or a log.

BREACH: the pages are compressed and one session's binding is a constant inside them, beside text a request can reflect. So the value in the
page is masked per response, ``b64url(pad) + "." + b64url(pad XOR binding)`` with a fresh random pad, and only the server unmasks it.

Token sign-in: the operator is one person, so the person part is the same for every token session; the session part still changes with every
sign-in, so a page of an earlier sign-in does not pass in a later one (the wipe of a change of sign-in is the owner's rule). Open mode (no
token): no session, no binding, no meta; the guard then behaves as before.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

HEADER = "X-OA-Binding"
#: Bytes of the binding: 128 bits of the HMAC are plenty for a value that is only compared.
SIZE = 16


def binding(secret_key: str, session_id: str, person_id: str) -> bytes:
    """The binding of this session and person (not secret on its own, but never shown unmasked)."""
    message = f"page-binding:{session_id}:{person_id}".encode()
    return hmac.new(secret_key.encode(), message, hashlib.sha256).digest()[:SIZE]


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def mask(value: bytes) -> str:
    """The value as the page carries it: a fresh pad every call, so two renders of one binding share nothing."""
    pad = secrets.token_bytes(len(value))
    return f"{_b64(pad)}.{_b64(bytes(a ^ b for a, b in zip(pad, value, strict=True)))}"


def unmask(masked: str) -> bytes | None:
    """The binding inside a masked value, or ``None`` when the text is not one."""
    if len(masked) > 100 or masked.count(".") != 1:
        return None
    try:
        pad_text, hidden_text = masked.split(".")
        pad, hidden = _unb64(pad_text), _unb64(hidden_text)
    except ValueError:
        return None
    if len(pad) != SIZE or len(hidden) != SIZE:
        return None
    return bytes(a ^ b for a, b in zip(pad, hidden, strict=True))


def page_value(secret_key: str, session_id: str, person_id: str) -> str:
    """The masked value for one response."""
    return mask(binding(secret_key, session_id, person_id))


def belongs(secret_key: str, session_id: str, person_id: str, masked: str) -> bool:
    """Whether a page's masked value was made for this session and person."""
    found = unmask(masked)
    return found is not None and hmac.compare_digest(found, binding(secret_key, session_id, person_id))
