"""The tools of an agent that run here: the HTTP Request Tool and the Code Tool (ADR-040).

Both are built from a tool node frozen into the snapshot and called with the model's arguments. They
follow the rules of the HTTP node and the Code node: the guarded HTTP path (SSRF rules, pinned
addresses, no redirect, capped body), the Code node's switches and limits.

Model values never meet a reference: the templates are rendered first (``${secret:...}``,
``${var...}``, ``${node...}``), then every ``{name}`` of a declared parameter is replaced in one pass.
A model that writes ``${secret:X}`` sends exactly that text, and a filled-in value is not filled again.
A parameter is not allowed in the scheme or host of the URL: the model never picks where a request goes.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from openartifact.agents.handover import HANDOVER_KIND
from openartifact.agents.tool_config import parse_parameters
from openartifact.agents.tools import LOCAL_TOOLS, Tool, ToolContext
from openartifact.comments.origin import mark_tool_origin
from openartifact.credentials.refs import SecretReferenceError, names_in, parse_name_lines
from openartifact.engine.code_runner import execute
from openartifact.engine.context import ContextError, RunView
from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    dot_segments_added,
    guarded_exchange,
    parse_headers,
)
from openartifact.engine.postgres_runner import PostgresError, bind_values, run_query
from openartifact.engine.sqlite_runner import APP_SOURCE, SqliteError, blocked_names
from openartifact.engine.sqlite_runner import run_query as run_sqlite_query
from openartifact.graph import field_schema
from openartifact.graph.effects import writes as writes_of
from openartifact.graph.node_types import parse_status_spec
from openartifact.models import NodeKind
from openartifact.runtime.base import Job
from openartifact.runtime.policy import PolicyError, policy_for

#: The rows of a Postgres Tool answer, so that the answer (the rows as JSON) stays under the tool result limit.
TOOL_ANSWER_LIMIT_BYTES = 15 * 1024
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")


def secret_names(kind: str, config: Mapping[str, Any]) -> list[str]:
    """The secrets a local tool uses: ``${secret:NAME}`` in the request, the Code Tool's list."""
    if kind == NodeKind.HTTP_TOOL:
        return list(names_in(*(str(config.get(k) or "") for k in ("url", "headers", "body"))))
    if kind == NodeKind.CODE_TOOL:
        return list(parse_name_lines(str(config.get("secrets") or "")))
    if kind == NodeKind.POSTGRES_TOOL:
        return list(parse_name_lines(str(config.get("secret") or "")))
    if kind == NodeKind.KEENABLE_SEARCH:
        name = str(config.get("secret") or "").strip()
        return [name] if name else []
    return []


def _schema(declared: Mapping[str, str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {n: {"type": "string", "description": d} for n, d in declared.items()},
        "required": list(declared),
    }


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _fill(template: str, values: Mapping[str, str], *, encode: bool = False) -> str:
    """Every ``{name}`` of a given parameter replaced in one pass (others stay as they are)."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            return match.group(0)
        return quote(values[name], safe="") if encode else values[name]

    return _PLACEHOLDER.sub(replace, template)


def _is_json(body: str, headers: Mapping[str, str], declared: Mapping[str, str]) -> bool:
    """Whether the body is JSON: its Content-Type says so, or it is valid JSON with sample values."""
    if any(n.lower() == "content-type" and "json" in v.lower() for n, v in headers.items()):
        return True
    try:
        json.loads(_fill(body, dict.fromkeys(declared, "x")))
    except ValueError:
        return False
    return bool(body.strip())


def _json_escaped(value: str) -> str:
    """A value for the inside of a JSON string: quotes, backslashes and line breaks escaped."""
    return json.dumps(value, ensure_ascii=False)[1:-1]


def _check_placement(url: str) -> None:
    scheme, separator, rest = url.partition("://")
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0] if separator else url
    if "{" in scheme or "{" in authority:
        raise ValueError("A parameter is allowed in the path and the query of the URL only")


def build_http_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The HTTP Request Tool of a frozen tool node; :class:`ValueError` when it cannot be used."""
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    url_template = str(config.get("url") or "").strip()
    if not url_template:
        raise ValueError("The URL is empty")
    _check_placement(url_template)
    header_templates = parse_headers(str(config.get("headers") or ""))
    body_template = str(config.get("body") or "")
    method = str(config.get("method") or "GET")
    timeout = float(config.get("timeout_seconds") or 30)
    accepted = str(config.get("success_status") or "200-299")
    ranges = parse_status_spec(accepted)
    allow_private = bool(config.get("allow_private")) and context.allow_private_networks
    limit = int(getattr(context.limits, "http_response_limit_bytes", 1024 * 1024))
    view: RunView = context.view or RunView()
    secrets = dict(context.secrets)

    async def run(arguments: dict[str, Any]) -> str:
        used = " ".join([url_template, body_template, *header_templates.values()])
        wanted = set(_PLACEHOLDER.findall(used))
        for name in declared:
            if name in wanted and arguments.get(name) is None:
                return f"Error: the parameter {name} is missing"
        values = {n: _text(arguments[n]) for n in declared if arguments.get(n) is not None}
        try:
            url = _fill(
                view.render(url_template, secrets=secrets, percent_encode=True), values, encode=True
            )
            if dot_segments_added(
                url_template, url
            ):  # N-05: a value of the model may not climb out of the author's path
                return "Error: a parameter in the path of the URL may not be '.' or '..'"
            headers = {
                name: _fill(view.render(value, secrets=secrets), values)
                for name, value in header_templates.items()
            }
            body = view.render(body_template, secrets=secrets)
            if _is_json(body, headers, declared):
                # a value goes inside a JSON string: it cannot end the string and add fields
                body = _fill(body, {n: _json_escaped(v) for n, v in values.items()})
            else:
                body = _fill(body, values)
        except (ContextError, SecretReferenceError) as error:
            return f"Error: {error}"
        for name, value in headers.items():
            if any((ord(c) < 32 and c != "\t") or ord(c) == 127 for c in value):
                return f"Error: The header '{name}' has a control character"
        headers = mark_tool_origin(
            headers
        )  # the server refuses to let a tool answer a question (ADR-110)
        try:
            async with asyncio.timeout(timeout):
                got = await guarded_exchange(
                    method,
                    url,
                    headers,
                    body.encode("utf-8") if body else None,
                    timeout=timeout,
                    limit=limit,
                    allow_private=allow_private,
                )
        except (AddressRefusedError, ConnectFailedError) as error:
            return f"Error: {error}"
        except TimeoutError:
            return f"Error: Timeout after {timeout:g} s"
        except ValueError as error:
            return f"Error: {error}"
        except httpx.HTTPError as error:
            return f"Error: the request failed ({type(error).__name__})"
        answer = f"HTTP {got.status}\n{got.text}"
        if not any(low <= got.status <= high for low, high in ranges):
            return f"Error: {answer}"
        return answer

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _schema(declared),
        run,
        writes=writes_of(NodeKind.HTTP_TOOL, config),
    )


def build_code_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The Code Tool of a frozen tool node; :class:`ValueError` when the Code node's rules forbid it. It runs through the same
    policy and runtime as an Execute Command node (ADR-113): the model's arguments are data in ``context.json``, never code."""
    from openartifact.engine.executors import (
        CODE_DISABLED_REASON,
        OPEN_MODE_CODE_REASON,
        Limits,
        operator_limits,
    )

    if not isinstance(
        context.limits, Limits
    ):  # never a default: Limits() would run the code unsandboxed and switched on
        raise ValueError("The Execute Command Tool needs the limits of the run")
    limits = context.limits
    if not limits.code_nodes_enabled:
        raise ValueError(CODE_DISABLED_REASON)
    if limits.code_blocked_in_open_mode:
        raise ValueError(OPEN_MODE_CODE_REASON)
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    names = parse_name_lines(str(config.get("secrets") or ""))
    try:
        policy = policy_for(NodeKind.CODE_TOOL.value, config, operator_limits(limits), tuple(names))
    except PolicyError as error:
        raise ValueError(error.message) from None
    env = {n: context.secrets[n] for n in names if n in context.secrets}
    view: RunView = context.view or RunView()
    code = str(config.get("code") or "")

    async def run(arguments: dict[str, Any]) -> str:
        data = json.loads(view.dumps())
        data["input"] = arguments
        job = Job(
            policy,
            code,
            json.dumps(data, ensure_ascii=False),
            env,
            str(frozen.get("node_id") or ""),
        )
        result = await execute(job, limits.runtime, limits.audit)
        output = (result.output or "").rstrip("\n")
        if result.outcome != "pass":
            return f"Error: {result.reason or 'the code failed'}" + (
                f"\n{output}" if output else ""
            )
        return output

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _schema(declared),
        run,
        writes=writes_of(NodeKind.CODE_TOOL, config),
    )


def build_postgres_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The Postgres Tool of a frozen tool node (ADR-041): the author's statement, the model's values as its
    parameters (``$1`` is the first declared parameter); :class:`ValueError` when it cannot be used."""
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    secret = str(config.get("secret") or "").strip()
    query = str(config.get("query") or "")
    if not secret:
        raise ValueError("No secret with the connection URL is set")
    if not query.strip():
        raise ValueError("The query is empty")
    try:
        bind_values(query, ["x"] * len(declared))  # the placeholders and the parameters must agree
    except PostgresError as error:
        raise ValueError(str(error)) from None
    url = context.secrets.get(secret)
    if not url:
        raise ValueError(f"The secret {secret} is not available")
    allow_write = bool(config.get("allow_write"))
    allow_private = bool(config.get("allow_private")) and context.allow_private_networks
    timeout = float(config.get("timeout_seconds") or 30)
    max_rows = int(config.get("max_rows") or 100)
    names = list(declared)

    async def run(arguments: dict[str, Any]) -> str:
        for name in names:
            if arguments.get(name) is None:
                return f"Error: the parameter {name} is missing"
        try:
            result = await run_query(
                url,
                query,
                [_text(arguments[name]) for name in names],
                allow_write=allow_write,
                allow_private=allow_private,
                timeout=timeout,
                max_rows=max_rows,
                max_bytes=TOOL_ANSWER_LIMIT_BYTES,
            )
        except PostgresError as error:
            return f"Error: {error}"
        return json.dumps(
            {"rows": result.rows, "row_count": result.row_count, "truncated": result.truncated},
            ensure_ascii=False,
        )

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _schema(declared),
        run,
        writes=writes_of(NodeKind.POSTGRES_TOOL, config),
    )


def build_sqlite_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The SQLite Tool of a frozen tool node (ADR-068): the author's read-only statement on the views of a data source, the model's
    values as its parameters (``?1`` is the first declared parameter); :class:`ValueError` when it cannot be used."""
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    query = str(config.get("query") or "")
    if not query.strip():
        raise ValueError("The query is empty")
    name = str(config.get("source") or APP_SOURCE)
    source = context.limits.data_sources.get(name)
    if source is None:
        raise ValueError(f"The data source '{name}' is not there")
    try:
        blocked = blocked_names(str(config.get("blocked") or ""))
    except SqliteError as error:
        raise ValueError(str(error)) from None
    timeout = float(config.get("timeout_seconds") or 30)
    max_rows = int(config.get("max_rows") or 100)
    names = list(declared)

    async def run(arguments: dict[str, Any]) -> str:
        for param in names:
            if arguments.get(param) is None:
                return f"Error: the parameter {param} is missing"
        try:
            result = await run_sqlite_query(
                source,
                query,
                [_text(arguments[param]) for param in names],
                blocked=blocked,
                timeout=timeout,
                max_rows=max_rows,
                max_bytes=TOOL_ANSWER_LIMIT_BYTES,
            )
        except SqliteError as error:
            return f"Error: {error}"
        return json.dumps(
            {"rows": result.rows, "row_count": result.row_count, "truncated": result.truncated},
            ensure_ascii=False,
            default=str,
        )

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _schema(declared),
        run,
        writes=False,
    )


def build_handover_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The Hand Over Tool of a frozen tool node (ADR-080): the model's parameters are exactly the node's fields; a call is checked on the
    server and answers 'handed over', or the exact list of what is wrong so that the model can call again."""
    config = frozen.get("config") or {}
    try:
        fields = field_schema.normalise(config.get("fields") or [])
    except ValueError as error:
        raise ValueError(str(error)) from None
    if not fields:
        raise ValueError("No fields are defined: the model would have nothing to hand over")
    limit = int(config.get("max_bytes") or field_schema.DEFAULT_DOCUMENT_BYTES)
    sink = context.handovers
    node = {
        "id": str(frozen.get("node_id") or ""),
        "name": str(frozen.get("name") or "Hand over"),
        "kind": HANDOVER_KIND,
    }

    async def run(arguments: dict[str, Any]) -> str:
        problems = field_schema.validate(fields, arguments, limit)
        if sink is not None:
            sink.call(node, None if problems else field_schema.clean(fields, arguments))
        if problems:
            return (
                "Error: the document was not accepted: "
                + "; ".join(problems)
                + ". Call the tool again with a corrected document."
            )
        return "handed over"

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        field_schema.json_schema(fields),
        run,
        writes=False,
        data_only=True,  # the document stays in the run as data (ADR-080): text like ${var.x} is kept, never refused
    )


def build_keenable_search_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The Keenable Search Tool of a frozen tool node: search the internet or read a page found by a search in this run.

    The service address is fixed (never user-configurable). Page reading is only allowed for URLs that appeared
    in search results of the same run (egress protection against data exfiltration via arbitrary URLs).
    """
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    secret = str(config.get("secret") or "").strip()
    if not secret:
        raise ValueError("No credential is set")
    api_key = context.secrets.get(secret)
    if not api_key:
        raise ValueError(f"The credential {secret} is not available")
    timeout = float(config.get("timeout_seconds") or 30)
    limit = int(getattr(context.limits, "http_response_limit_bytes", 1024 * 1024))
    view: RunView = context.view or RunView()
    #: URLs discovered by search results, used to gate page-read calls (egress protection).
    allowed_urls: set[str] = getattr(context, "allowed_urls", set())

    def _url_match(candidate: str, allowed: Collection[str]) -> bool:
        """Check whether *candidate* (with or without path) matches any allowed URL."""
        try:
            parsed = urlparse(candidate)
            candidate_base = f"{parsed.scheme}://{parsed.netloc}"
        except Exception:
            return False
        for base in allowed:
            try:
                base_parsed = urlparse(base)
                base_url = f"{base_parsed.scheme}://{base_parsed.netloc}"
            except Exception:
                continue
            if candidate == base or candidate_base == base_url:
                return True
        return False

    async def run(arguments: dict[str, Any]) -> str:
        mode = _text(arguments.get("mode")) if arguments.get("mode") is not None else ""
        if mode not in ("search", "read"):
            return f'Error: mode must be "search" or "read", got "{mode}"'
        if mode == "search":
            query = _text(arguments.get("query")) if arguments.get("query") is not None else ""
            if not query:
                return "Error: query is required for search"
            try:
                async with asyncio.timeout(timeout):
                    got = await guarded_exchange(
                        "POST",
                        f"{_KEENABLE_API_URL}/search",
                        {
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json.dumps({"q": query}).encode("utf-8"),
                        timeout=timeout,
                        limit=limit,
                        allow_private=False,
                    )
            except (AddressRefusedError, ConnectFailedError, ValueError) as error:
                return f"Error: could not reach the search service ({error})"
            except TimeoutError:
                return f"Error: search timed out after {timeout:g} s"
            except httpx.HTTPError as error:
                return f"Error: search failed ({type(error).__name__})"
            text = got.text
            # Extract URLs from the result and register them as allowed for page reading.
            try:
                data = json.loads(text)
                urls = set()
                for item in data.get("results", data.get("items", [])):
                    url = (
                        item.get("url")
                        or item.get("link")
                        or item.get("destination")
                        or item.get("href", "")
                    )
                    if url and isinstance(url, str):
                        urls.add(url)
                allowed_urls.update(urls)
            except (ValueError, TypeError):
                pass  # not JSON or unexpected shape: still return the raw result
            return text
        # mode == "read"
        url = _text(arguments.get("url")) if arguments.get("url") is not None else ""
        if not url:
            return "Error: url is required for read"
        if not _url_match(url, allowed_urls):
            return (
                f'Error: read is blocked for "{url}"; only pages from search results may be read'
            )
        try:
            async with asyncio.timeout(timeout):
                got = await guarded_exchange(
                    "GET",
                    url,
                    {
                        "Authorization": f"Bearer {api_key}",
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    },
                    None,
                    timeout=timeout,
                    limit=limit,
                    allow_private=False,
                )
        except (AddressRefusedError, ConnectFailedError, ValueError) as error:
            return f"Error: could not fetch the page ({error})"
        except TimeoutError:
            return f"Error: read timed out after {timeout:g} s"
        except httpx.HTTPError as error:
            return f"Error: fetch failed ({type(error).__name__})"
        return got.text

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _schema(declared),
        run,
        writes=writes_of(NodeKind.KEENABLE_SEARCH, config),
    )


LOCAL_TOOLS[NodeKind.HTTP_TOOL] = build_http_tool
LOCAL_TOOLS[NodeKind.CODE_TOOL] = build_code_tool
LOCAL_TOOLS[NodeKind.POSTGRES_TOOL] = build_postgres_tool
LOCAL_TOOLS[NodeKind.SQLITE_TOOL] = build_sqlite_tool
LOCAL_TOOLS[NodeKind.HANDOVER_TOOL] = build_handover_tool
LOCAL_TOOLS[NodeKind.KEENABLE_SEARCH] = build_keenable_search_tool


#: Fixed address of the Keenable search service.
_KEENABLE_API_URL = "https://api.keenable.com/v1"
