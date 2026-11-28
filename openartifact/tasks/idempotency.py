"""Creating an artifact twice by the same request makes one artifact (ADR-110).

A caller gives a key with its request to create (the API: the header ``Idempotency-Key``; the MCP tool: ``request_key``; the Artifact node
derives one from the run, the node and how often it ran). The key is stored with a digest of the request and the artifact it made, in the
same transaction as the artifact. The same key with the same request again gives that artifact back and makes none; the same key with
another request is refused (422): a key stands for one request. Equal contents are never refused by themselves: the same title with
another key is a second card. A key is kept for :data:`WINDOW`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.exceptions import ArtifactError
from openartifact.models import CreateRequest

#: How long a key is remembered.
WINDOW = timedelta(hours=24)
#: The longest key a caller may give (the stored key adds where it came from in front).
KEY_MAX_LENGTH = 160
OTHER_REQUEST = "This idempotency key was used for another request"
GONE = "The artifact this request created has been deleted"


def check_key(key: str) -> str:
    """The key as given, or 422 when it is empty or too long."""
    cleaned = key.strip()
    if not cleaned or len(cleaned) > KEY_MAX_LENGTH:
        raise ArtifactError(422, f"An idempotency key is 1 to {KEY_MAX_LENGTH} characters")
    return cleaned


def digest(request: dict[str, Any]) -> str:
    """SHA-256 of the request as canonical JSON."""
    return hashlib.sha256(
        json.dumps(request, sort_keys=True, default=str, separators=(",", ":")).encode()
    ).hexdigest()


async def earlier(session: AsyncSession, key: str, request_digest: str) -> str | None:
    """The id of the artifact an earlier request with ``key`` created, or ``None`` when there was none in the window. 422 when the key
    stood for another request, 409 when its artifact was deleted since."""
    row = await session.get(CreateRequest, key)
    if row is None:
        return None
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
    if created < datetime.now(UTC) - WINDOW:
        await session.delete(row)
        await session.flush()
        return None
    if row.digest != request_digest:
        raise ArtifactError(422, OTHER_REQUEST)
    if row.task_id is None:
        raise ArtifactError(409, GONE)
    return row.task_id


async def remember(session: AsyncSession, key: str, request_digest: str, task_id: str) -> None:
    """Store the key with the artifact it made (in the caller's transaction) and forget the keys older than the window."""
    now = datetime.now(UTC)
    await session.execute(delete(CreateRequest).where(CreateRequest.created_at < now - WINDOW))
    session.add(CreateRequest(key=key, digest=request_digest, task_id=task_id, created_at=now))
    await session.flush()
