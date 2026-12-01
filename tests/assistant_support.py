"""What the tests of the assistant's tools share: calling a tool of the toolbox of a session and reading its answer (card #259, #269)."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from openartifact import database
from openartifact.assistant import session as run
from openartifact.assistant.frame import DATA_BEGIN, DATA_END
from openartifact.assistant.freeze import freeze_assistant


def raw(api: TestClient, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, str]:
    """Call a tool of the toolbox of a session: (error, the text the model reads, frame included)."""

    async def work() -> tuple[bool, str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments or {})
        )
        return record.error, record.result

    assert api.portal is not None
    result: tuple[bool, str] = api.portal.call(work)
    return result


def unframed(text: str) -> tuple[str | None, str]:
    """The text between the frame lines and what the frame says it is (``None`` for the source when there is no frame)."""
    head, _, rest = DATA_BEGIN.partition("{source}")
    if not text.startswith(head):
        return None, text
    first, _, body = text.partition("\n")
    assert first.endswith(rest), first
    assert body.endswith("\n" + DATA_END), body[-80:]
    return first[len(head) : len(first) - len(rest)], body[: -len(DATA_END) - 1]


def use(api: TestClient, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
    """Call a tool and return (error, its answer as JSON with the frame taken off, or the error text)."""
    error, text = raw(api, name, arguments)
    return error, text if error else json.loads(unframed(text)[1])
