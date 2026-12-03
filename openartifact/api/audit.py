"""The security events of the routes that manage access and configuration (WP-06), written in one place.

:class:`AuditTrail` sits inside the access gate (it knows who asks) and writes an event for every request to a route of
:data:`AUDITED`, with the outcome its status gives: ``ok`` below 400, ``refused`` for 401/403, ``failed`` otherwise. A
successful change of a credential is written by the credential service itself (it knows the name and the type), so here only
its refusals and failures are. Nothing of the request's body is read: the event names the route and its path parameter.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: ``(method, path pattern, action, service writes the success)``; ``target`` is the pattern's group of that name, if any.
AUDITED: tuple[tuple[str, re.Pattern[str], str, bool], ...] = tuple(
    (method, re.compile(pattern), action, by_service)
    for method, pattern, action, by_service in (
        ("POST", r"^/api/credentials/(?P<target>internal|external)$", "credential.create", True),
        ("PATCH", r"^/api/credentials/(?P<target>[^/]+)$", "credential.update", True),
        ("PUT", r"^/api/credentials/(?P<target>[^/]+)/enabled$", "credential.switch", True),
        (
            "POST",
            r"^/api/credentials/(?P<target>[^/]+)/(rotate|revoke|test)$",
            "credential.change",
            True,
        ),
        ("DELETE", r"^/api/credentials/(?P<target>[^/]+)$", "credential.delete", True),
        ("PUT", r"^/api(?:/v1)?/secrets/(?P<target>[^/]+)$", "secret.store", False),
        ("DELETE", r"^/api(?:/v1)?/secrets/(?P<target>[^/]+)$", "secret.delete", False),
        ("POST", r"^/api(?:/v1)?/providers$", "provider.create", False),
        ("POST", r"^/api(?:/v1)?/providers/test$", "provider.test", False),
        ("PATCH", r"^/api(?:/v1)?/providers/(?P<target>[^/]+)$", "provider.update", False),
        ("DELETE", r"^/api(?:/v1)?/providers/(?P<target>[^/]+)$", "provider.delete", False),
        (
            "POST",
            r"^/api(?:/v1)?/providers/(?P<target>[^/]+)/(?:test|models/refresh|models)$",
            "provider.models",
            False,
        ),
        (
            "PATCH",
            r"^/api(?:/v1)?/providers/(?P<target>[^/]+)/models/[^/]+$",
            "provider.models",
            False,
        ),
        (
            "DELETE",
            r"^/api(?:/v1)?/providers/(?P<target>[^/]+)/models/[^/]+$",
            "provider.models",
            False,
        ),
        ("PUT", r"^/api(?:/v1)?/settings/personal$", "settings.personal", False),
        ("POST", r"^/api/assistant/sessions$", "assistant.start", False),
        (
            "POST",
            r"^/api/assistant/sessions/(?P<target>[^/]+)/confirm-start$",
            "assistant.confirm_start",
            False,
        ),
        ("PUT", r"^/api/settings/assistant$", "settings.assistant", False),
        # the handbook sync (card #283): the route writes the success of a sync and of a change (it knows the result), here are the refusals
        ("POST", r"^/api/settings/handbook/sync$", "handbook.sync", True),
        ("PUT", r"^/api(?:/v1)?/settings/run-limits$", "settings.run_limits", False),
        ("PUT", r"^/api(?:/v1)?/settings/retention$", "settings.retention", False),
        ("PUT", r"^/api(?:/v1)?/settings/stop$", "settings.stop_switch", False),
        (
            "POST",
            r"^/api(?:/v1)?/settings/storage/(?P<target>clean|shrink)$",
            "settings.storage",
            False,
        ),
        (
            "POST",
            r"^/api(?:/v1)?/settings/runtimes/(?P<target>[^/]+)/(?:install|rollback)$",
            "settings.runtime",
            False,
        ),
        ("DELETE", r"^/api/sessions$", "session.revoke_others", False),
        ("DELETE", r"^/api/sessions/(?P<target>[^/]+)$", "session.revoke", False),
    )
)


def _outcome(status: int) -> Literal["ok", "refused", "failed"]:
    if status < 400:
        return "ok"
    return "refused" if status in (401, 403) else "failed"


class AuditTrail:
    """ASGI middleware: the security event of each audited request, after its answer started."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        found = next(
            (
                (action, by_service, match)
                for method, pattern, action, by_service in AUDITED
                if scope["method"] == method and (match := pattern.match(scope["path"]))
            ),
            None,
        )
        if found is None:
            await self.app(scope, receive, send)
            return
        action, by_service, match = found
        status = 500

        async def watching(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, watching)
        finally:
            outcome = _outcome(status)
            log = getattr(getattr(scope.get("app"), "state", None), "security_log", None)
            if log is not None and not (by_service and outcome == "ok"):
                target = match.groupdict().get("target") or ""
                detail: dict[str, Any] = {"status": status, "path": scope["path"]}
                if action.startswith(
                    "assistant."
                ):  # the fields every event of the assistant has (card #288)
                    started = (scope.get("state") or {}).get("assistant_session_id")
                    detail |= {"channel": "assistant", "session_id": target or started or ""}
                await log.record(action, outcome, target, detail)
