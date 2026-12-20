"""The dictionary as the files the browser loads (ADR-190, ADR-056): one script per language, the language over English (as ``i18n.messages``).

The page names the file in its head as a deferred classic script, so it has run before any module does (``static/js/i18n.js`` reads
what it set; no module waits for it, see the header of that file). The file holds dictionary strings only, never a string that comes
from the database: it is public content under the immutable class of ``/static/<build>/`` (ADR-192)."""

from __future__ import annotations

import json

from openartifact import i18n

#: The media type of the file: a classic script (the server adds the charset: UTF-8).
MEDIA_TYPE = "text/javascript"
#: The one property of ``globalThis`` the file sets. ``static/js/i18n.js`` reads it, and nothing else does.
DICTIONARY_GLOBAL = "__openartifactDictionary"

#: What a single-quoted string literal of a script must not hold raw, besides the backslash and the quote: the two line separators
#: (a line end to older engines) and ``<`` (so ``</script`` cannot occur, though a script file has no tag to close).
_ESCAPED = {"\\": "\\\\", "'": "\\'", "\u2028": "\\u2028", "\u2029": "\\u2029", "<": "\\u003c"}


def dictionary_file(code: str) -> bytes:
    """The dictionary of one language as a script, the same bytes for the same texts: ``globalThis.<DICTIONARY_GLOBAL>=JSON.parse('...')``.

    A JSON text parses faster than an object literal of the same size. The text is compact JSON (keys sorted, UTF-8); it sits in a
    single-quoted literal because JSON is full of double quotes, so almost nothing needs an escape (and the file stays small)."""
    text = json.dumps(
        i18n.messages(code), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    literal = "".join(_ESCAPED.get(char, char) for char in text)
    return f"globalThis.{DICTIONARY_GLOBAL}=JSON.parse('{literal}');\n".encode()


def dictionary_path(code: str) -> str:
    """The path of a language's dictionary, relative to the static prefix (what ``static_url`` takes)."""
    return f"i18n/{code}.js"
