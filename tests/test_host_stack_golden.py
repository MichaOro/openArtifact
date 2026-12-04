"""The HTTP stack of the host is identical to what it was before middleware, error handlers and the ``/mcp`` route became slots of the core
(ADR-131, addendum 10): the middleware in the order a request meets it (class and options), the built stack, the map of exception
handlers (order and function), the position of ``/mcp`` among the routes, and the answers to a handful of requests (status, headers,
body shape) for a page, an API call, a missing path, a rejected input, each kind of error and each refusal of the hardening.
``tests/fixtures/host_stack_golden.json`` changes only with a deliberate change of the stack, in the same commit
(``WRITE_HOST_STACK_GOLDEN=1 pytest tests/test_host_stack_golden.py`` writes it)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.exceptions import ArtifactError, ConfigurationError, OpenArtifactError
from tests.golden_support import health_without_version

GOLDEN = Path(__file__).parent / "fixtures" / "host_stack_golden.json"
#: Headers that differ from one answer to the next.
VARYING = {"date", "server"}


def _name(target: Any) -> str:
    if not hasattr(target, "__qualname__"):
        target = type(target)
    return f"{target.__module__}.{target.__qualname__}"


def _option(value: Any) -> Any:
    if isinstance(value, Settings):
        return "<Settings>"
    if isinstance(value, str | int | float | bool | list | tuple | type(None)):
        return value
    return f"<{type(value).__name__}>"


def stack(app: FastAPI) -> dict[str, Any]:
    """The middleware as registered (outermost first, as Starlette builds it) and as built (what really wraps what)."""
    registered = [
        {"class": _name(m.cls), "options": {k: _option(v) for k, v in sorted(m.kwargs.items())}}
        for m in app.user_middleware
    ]
    built: list[str] = []
    layer: Any = app.build_middleware_stack()
    while layer is not None:
        built.append(_name(layer))
        layer = getattr(layer, "app", None)
    return {
        "registered": registered,
        "built": built,
        "exception_handlers": [
            [_name_of_key(k), _handler_name(h)] for k, h in app.exception_handlers.items()
        ],
        "mcp_position": [
            i for i, r in enumerate(app.router.routes) if getattr(r, "path", "") == "/mcp"
        ],
        "first_routes": [getattr(r, "path", "") for r in app.router.routes][:8],
    }


def _handler_name(handler: Any) -> str:
    """The function's own name: where it is written (``app.py`` or a module of the distribution) is not what the golden pins."""
    return (
        str(handler.__name__) if handler.__module__.startswith("openartifact.") else _name(handler)
    )


def _name_of_key(key: Any) -> str:
    return str(key) if isinstance(key, int) else _name(key)


def _app(settings: Settings) -> FastAPI:
    app = _create_app(settings)
    raised: dict[str, Exception] = {}

    @app.get("/_boom/{kind}")
    async def _boom(kind: str) -> None:
        raise raised[kind]

    @app.get("/_typed")
    async def _typed(count: int) -> dict[str, int]:
        return {"count": count}

    raised["refusal"] = ArtifactError(409, "bad artifact", code="taken")
    raised["app"] = OpenArtifactError("generic")
    raised["config"] = ConfigurationError("no db")
    raised["unexpected"] = RuntimeError("internal detail")
    return app


def answer(response: Any) -> dict[str, Any]:
    headers = {k: v for k, v in sorted(response.headers.items()) if k not in VARYING}
    body: Any
    if "html" in response.headers.get("content-type", ""):
        headers.pop(
            "content-length", None
        )  # a page carries values of the moment; its markup is pinned by the page tests
        body = {"html": True}
    elif "json" in response.headers.get("content-type", ""):
        body = response.json()
    else:
        body = {
            "sha256": hashlib.sha256(response.content).hexdigest()[:16],
            "bytes": len(response.content),
        }
    return {"status": response.status_code, "headers": headers, "body": body}


def health_answer(response: Any) -> dict[str, Any]:
    """The answer of ``/health`` with the application's version replaced by a placeholder, so a release changes no golden."""
    out = answer(response)
    out["body"], out["headers"]["content-length"] = health_without_version(
        out["body"], out["headers"]["content-length"]
    )
    return out


def samples(settings: Settings) -> dict[str, Any]:
    """The answers of a running application (database, MCP server and loops started by the lifespan)."""
    bearer = {"authorization": f"Bearer {settings.api_token}"} if settings.api_token else {}
    out: dict[str, Any] = {}
    with TestClient(_app(settings), raise_server_exceptions=False, headers=bearer) as client:
        out["health"] = health_answer(client.get("/health"))
        out["page"] = answer(client.get("/"))
        out["api"] = answer(client.get("/api/tasks"))
        out["missing"] = answer(client.get("/no-such-path"))
        out["unprocessable"] = answer(client.get("/_typed?count=abc"))
        for kind in ("refusal", "app", "config", "unexpected"):
            out[f"error-{kind}"] = answer(client.get(f"/_boom/{kind}"))
        out["foreign-host"] = answer(client.get("/api/tasks", headers={"host": "evil.example"}))
        out["too-large"] = answer(
            client.post("/api/tasks", content=b"x" * (settings.max_request_bytes + 1))
        )
        out["cross-site"] = answer(
            client.post("/api/tasks", json={}, headers={"origin": "http://evil.example"})
        )
        out["mcp"] = answer(client.post("/mcp", json={}))
    return out


def observed(settings: Settings) -> dict[str, Any]:
    guarded = settings.model_copy(
        update={"api_token": "t" * 40, "secret_key": "s" * 40, "debug": True}
    )
    return {
        "stack": stack(_app(settings)),
        "stack_with_token": stack(_app(guarded)),
        "open": samples(settings),
        "token_debug": samples(guarded),
    }


def test_the_middleware_the_handlers_and_the_answers_are_as_they_were(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(update={"allowed_hosts": "testserver", "debug": False})
    found = observed(settings)
    if os.environ.get("WRITE_HOST_STACK_GOLDEN"):
        GOLDEN.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert found == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_the_golden_covers_every_kind_of_answer() -> None:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for key in ("open", "token_debug"):
        statuses = {name: a["status"] for name, a in golden[key].items()}
        assert statuses["page"] == 200 and statuses["api"] == 200
        assert statuses["missing"] == 404 and statuses["unprocessable"] == 422
        assert statuses["error-refusal"] == 409 and statuses["error-app"] == 400
        assert statuses["error-config"] == 503 and statuses["error-unexpected"] == 500
        assert statuses["foreign-host"] == 400 and statuses["too-large"] == 413
        assert statuses["cross-site"] == 403
    assert golden["stack"]["registered"][0]["class"].endswith("SecurityHeaders")
    assert golden["stack"]["registered"][-1]["class"].endswith("AuditTrail")
