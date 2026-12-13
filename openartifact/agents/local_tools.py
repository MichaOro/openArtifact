"""The tools of an agent that run here: the HTTP Request Tool and the Code Tool (ADR-040, ADR-117).

Both are built from a tool node frozen into the snapshot and called with the model's arguments. They
follow the rules of the HTTP node and the Code node: the guarded HTTP path (SSRF rules, pinned
addresses, no redirect, capped body), the Code node's switches and limits.

The HTTP Request Tool only reads (ADR-117): the model gives the address, the method is GET or HEAD, and the tool has no header, body or
secret and no private-network switch. A stored node of the first kind of this tool (ADR-040: the author's URL, headers, body, other
methods) is refused when it is built; nothing is changed or deleted.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from openartifact.agents import keenable
from openartifact.agents.handover import HANDOVER_KIND
from openartifact.agents.search_tools import mark_untrusted, wrap_untrusted
from openartifact.agents.tool_config import (
    HTTP_TOOL_READ_METHODS,
    http_tool_problem,
    parse_parameters,
)
from openartifact.agents.tools import LOCAL_TOOLS, TOOL_RESULT_LIMIT_BYTES, Tool, ToolContext
from openartifact.agents.web_text import html_to_text
from openartifact.comments.origin import mark_tool_origin
from openartifact.credentials.refs import parse_name_lines
from openartifact.engine.code_runner import execute
from openartifact.engine.context import RunView
from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    guarded_exchange,
)
from openartifact.engine.limits import content_chars
from openartifact.engine.long_values import ANSWER_PREFIX, spill
from openartifact.engine.postgres_runner import PostgresError, bind_values, run_query
from openartifact.engine.results import ResultFile
from openartifact.engine.sqlite_runner import APP_SOURCE, SqliteError, blocked_names
from openartifact.engine.sqlite_runner import run_query as run_sqlite_query
from openartifact.graph import field_schema
from openartifact.graph.effects import writes as writes_of
from openartifact.graph.node_types import parse_status_spec
from openartifact.models import NodeKind
from openartifact.runtime.base import Job
from openartifact.runtime.policy import PolicyError, policy_for
from openartifact.schemas_common import BODY_MAX_LENGTH

#: What of the result limit of the box (ADR-170) the answer of a row tool keeps free for what is not a row: ``{"rows": [...], "row_count": n, "truncated": ...}``.
ANSWER_ENVELOPE_BYTES = 256


#: What of the result limit of the box the answer of a web tool keeps free for the frame that marks it as content from the internet and a note.
WEB_FRAME_BYTES = 1024


def web_bytes(context: ToolContext) -> int:
    """The most bytes of text a Keenable answer shows: what the box keeps of a result (the limit of the agent node, ADR-170), less the room of the frame. It was
    15 KiB whatever the node's limit was (ADR-142, second pass)."""
    kept = context.result_limit() if context.result_limit else TOOL_RESULT_LIMIT_BYTES
    return max(1024, kept - WEB_FRAME_BYTES)


def answer_bytes(context: ToolContext, max_rows: int) -> int:
    """The most bytes of rows a Postgres or SQLite Tool puts in its answer: what the box keeps of a result (the limit of the agent node, ADR-170;
    16 KiB where the box is the default one), less the room of the rest of the answer, so the answer fits whole and ends at a row, not in the middle
    of one (ADR-142, second pass: it was 15 KiB whatever the node's limit)."""
    kept = context.result_limit() if context.result_limit else TOOL_RESULT_LIMIT_BYTES
    return max(1024, kept - ANSWER_ENVELOPE_BYTES - 2 * max_rows)


def secret_names(kind: str, config: Mapping[str, Any]) -> list[str]:
    """The secrets a local tool uses: the Code Tool's and the Postgres Tool's. The HTTP Request Tool uses none (ADR-117)."""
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


def _keenable_schema(declared: Mapping[str, str]) -> dict[str, Any]:
    """The Keenable tool's own parameters: ``mode`` is always there (search or read), whatever the author listed.

    The model fills only what the schema names; an empty list would make it call with ``{}`` and fail every time. The
    author's lines may reword the three parameters and add more, never remove or retype ``mode``.
    """
    fixed = {
        "mode": 'Either "search" (look something up) or "read" (fetch a page found by a search in this run). Always required.',
        "query": 'The search query. Needed for mode "search".',
        "url": 'The page address, exactly as a search result gave it. Needed for mode "read".',
        "recency": 'Optional, for mode "search": only pages published in the last "day", "week", "month" or "year". Leave it out for any age.',
    }
    properties: dict[str, Any] = {
        name: {"type": "string", "description": declared.get(name) or text}
        for name, text in fixed.items()
    }
    properties["mode"]["enum"] = ["search", "read"]
    properties["recency"]["enum"] = list(keenable.RECENCY)
    for name, text in declared.items():
        properties.setdefault(name, {"type": "string", "description": text})
    return {"type": "object", "properties": properties, "required": ["mode"]}


def _offset(value: Any) -> int | None:
    """The ``offset`` of a call (characters from 0, default 0); ``None`` for a value that is no such number."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


#: Texts the HTTP Request Tool reads; any other type (an image, a PDF, an archive) is reported, not decoded.
_READABLE_TYPES = ("text/", "application/json", "application/xml", "application/xhtml+xml")
_HTML_TYPES = ("text/html", "application/xhtml+xml")
#: The characters of a page one call shows by default: a part. A longer page comes in parts, the answer names where it ended and the model continues with ``offset``.
WEB_ANSWER_CHARS = 12000
#: The most characters the author may allow in one part: the length of a content string (ADR-142, second pass; it was 16000, when the toolbox cut every
#: result at 16 KiB; the limit of a node's box is its own setting now, ADR-170). The tool reads the length in effect (``limits.content_chars()``, in a
#: run the one it froze, ADR-178 addendum 3); this is its value at the default sizes.
WEB_ANSWER_MAX_CHARS = BODY_MAX_LENGTH
HEADERS_SHOWN = ("content-type", "content-length", "last-modified", "location")


def _is_readable(content_type: str) -> bool:
    kind = content_type.split(";")[0].strip().lower()
    return kind.startswith(_READABLE_TYPES) or kind.endswith(("+json", "+xml"))


def _dot_segment(url: str) -> bool:
    try:
        path = urlsplit(url.strip()).path
    except ValueError:
        return False
    return any(segment in (".", "..") for segment in path.split("/"))


def _where(url: str) -> str:
    """The address as the answer names it: scheme, host and path, no query or user part."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "the address"
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"[:300]


def build_http_tool(frozen: Mapping[str, Any], context: ToolContext) -> Tool:
    """The HTTP Request Tool of a frozen tool node (ADR-117): the model names a web page, the tool reads it with GET or HEAD.

    The author sets no address, header, body or secret and has no private-network switch: a private, loopback or metadata address is always
    refused, nothing is signed in, no redirect is followed, and what comes back is cut to *Max characters* and marked as content from the
    internet. :class:`ValueError` when the stored node still has settings of the first kind of this tool (ADR-040): it is refused, not changed.
    """
    config = frozen.get("config") or {}
    if problem := http_tool_problem(config):
        raise ValueError(problem)
    name = str(frozen.get("tool_name") or "tool")
    timeout = float(config.get("timeout_seconds") or 30)
    ranges = parse_status_spec(str(config.get("success_status") or "200-299"))
    max_chars = min(content_chars(), max(500, int(config.get("max_chars") or WEB_ANSWER_CHARS)))
    limit = int(getattr(context.limits, "http_response_limit_bytes", 1024 * 1024))

    async def run(arguments: dict[str, Any]) -> str:
        url = str(arguments.get("url") or "").strip()
        if not url:
            return "Error: the parameter url is missing"
        method = str(arguments.get("method") or "GET").strip().upper()
        if method not in HTTP_TOOL_READ_METHODS:
            return f"Error: this tool reads only: the method is GET or HEAD, not {method[:20]}"
        if any(ord(c) < 32 or ord(c) == 127 for c in url):
            return "Error: the address has a control character"
        if _dot_segment(url):
            return "Error: the path of the address may not contain '.' or '..'"
        try:
            async with asyncio.timeout(timeout):
                got = await guarded_exchange(
                    method,
                    url,
                    # only the marker of an agent's tool (ADR-110); no header of the author or the model, no credential
                    mark_tool_origin({}),
                    None,
                    timeout=timeout,
                    limit=limit,
                    allow_private=False,  # never opened, by no setting and no operator switch (ADR-117)
                )
        except (AddressRefusedError, ConnectFailedError) as error:
            return f"Error: {error}"
        except TimeoutError:
            return f"Error: Timeout after {timeout:g} s"
        except ValueError as error:
            return f"Error: {error}"
        except httpx.HTTPError as error:
            return f"Error: the request failed ({type(error).__name__})"
        kind = got.headers.get("content-type", "")
        if method == "HEAD":
            text = "\n".join(
                f"{header}: {got.headers[header]}"[:300]
                for header in HEADERS_SHOWN
                if header in got.headers
            )
        elif not got.text:
            text = ""
        elif kind and not _is_readable(kind):
            text = f"(not text: content type {kind[:80]})"
        elif kind.split(";")[0].strip().lower() in _HTML_TYPES:
            text = html_to_text(got.text)
        else:
            text = got.text
        offset = _offset(arguments.get("offset"))
        if offset is None:
            return "Error: offset is a whole number of characters from 0"
        shown = text[offset : offset + max_chars]
        end = offset + len(shown)
        more = end < len(text)
        where = f"characters {offset}-{end} of {len(text)}, " if offset else ""
        # ", cut" with no offset: the answer of the page is longer than the limit of the instance (a byte limit), there is no more to read
        cut = f", cut: continue with offset {end}" if more else ", cut" if got.truncated else ""
        note = f"{where}{len(shown)} characters{cut}"
        if (
            got.status in (301, 302, 303, 307, 308)
            and "location" in got.headers
            and method != "HEAD"
        ):
            shown += f"\nRedirect (not followed): {got.headers['location'][:500]}"
        answer = f"HTTP {got.status} from {_where(url)} ({note})\n" + wrap_untrusted(name, shown)
        if not any(low <= got.status <= high for low, high in ranges):
            return f"Error: {answer}"
        return answer

    return Tool(
        name,
        str(config.get("description") or "")
        or "Opens a web page with GET or HEAD and returns its text.",
        {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The address of the page, http or https."},
                "method": {
                    "type": "string",
                    "enum": list(HTTP_TOOL_READ_METHODS),
                    "description": "GET reads the page (default), HEAD only its headers.",
                },
                "offset": {
                    "type": "integer",
                    "description": "The first character of the page text to read, default 0. A page longer than one answer comes in parts: "
                    "the answer says where it ended, continue there.",
                },
            },
            "required": ["url"],
        },
        run,
        writes=False,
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
        data = json.loads(view.context_file())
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
                max_bytes=answer_bytes(context, max_rows),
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
                max_bytes=answer_bytes(context, max_rows),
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
        arguments = field_schema.read_lists(fields, arguments)
        problems = field_schema.validate(
            fields, arguments, None
        )  # the size is checked for what stays in the document: a long text is a file of the node (ADR-142)
        document: dict[str, Any] = {}
        files: list[ResultFile] = []
        if not problems:
            document, files = spill(
                fields, field_schema.clean(fields, arguments), limit, ANSWER_PREFIX
            )
            problem = field_schema.document_problem(document, limit)
            if problem:
                problems = [f"{problem}, also with its long texts left in files"]
        if sink is not None:
            sink.call(node, None if problems else document, files)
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

    The wire format is in ``agents/keenable.py``. The service address is fixed (never configurable). The credential is optional: without
    one the keyless endpoints of the service are used. Reading is only allowed for an address that a search of this run returned
    (protection against sending data out through an address the model made up); what comes back is marked as content from the internet.
    """
    config = frozen.get("config") or {}
    declared = parse_parameters(str(config.get("parameters") or ""))
    secret = str(config.get("secret") or "").strip()
    api_key: str | None = None
    if secret:
        api_key = context.secrets.get(secret)
        if not api_key:
            raise ValueError(f"The credential {secret} is not available")
    timeout = float(config.get("timeout_seconds") or 30)
    limit = int(getattr(context.limits, "http_response_limit_bytes", 1024 * 1024))
    results = max(
        1, min(int(config.get("max_results") or keenable.DEFAULT_RESULTS), keenable.MAX_RESULTS)
    )
    #: Addresses (normalised) that searches of this run returned; the context's set lives as long as the run.
    seen: set[str] = context.allowed_urls

    async def send(url: str, headers: dict[str, str], body: bytes) -> str:
        """The answer text of one call, or ``Error: ...``."""
        try:
            async with asyncio.timeout(timeout):
                got = await guarded_exchange(
                    "POST", url, headers, body, timeout=timeout, limit=limit, allow_private=False
                )
        except (AddressRefusedError, ConnectFailedError, ValueError) as error:
            return f"Error: could not reach the search service ({error})"
        except TimeoutError:
            return f"Error: the search service did not answer within {timeout:g} s"
        except httpx.HTTPError as error:
            return f"Error: the call to the search service failed ({type(error).__name__})"
        if got.status != 200:
            return keenable.failure(got.status, got.text, got.headers.get("retry-after"), api_key)
        return got.text

    async def run(arguments: dict[str, Any]) -> str:
        mode = _text(arguments.get("mode")) if arguments.get("mode") is not None else ""
        if mode not in ("search", "read"):
            return (
                f'Error: mode must be "search" or "read", got "{mode}". Call again with mode "search" and a query, '
                'or mode "read" and a url from a search result'
            )
        name = str(frozen.get("tool_name") or "Keenable")
        if mode == "search":
            query = (
                _text(arguments.get("query")).strip() if arguments.get("query") is not None else ""
            )
            if not query:
                return "Error: query is required for search"
            recency = (
                _text(arguments.get("recency")).strip().lower() if arguments.get("recency") else ""
            )
            if recency and recency not in keenable.RECENCY:
                return (
                    f'Error: recency must be one of {", ".join(keenable.RECENCY)}, got "{recency}"'
                )
            answer = await send(*keenable.search_request(query, results, recency or None, api_key))
            if answer.startswith("Error:"):
                return answer
            formatted = keenable.format_search(answer, recency or None)
            if isinstance(formatted, str):
                return formatted
            text, urls = formatted
            seen.update(urls)
            return mark_untrusted(name, text, web_bytes(context))
        url = _text(arguments.get("url")).strip() if arguments.get("url") is not None else ""
        if not url:
            return "Error: url is required for read"
        if not keenable.allowed(url, seen):
            return f'Error: read is blocked for "{_where(url)}"; only addresses that a search of this run returned may be read'
        answer = await send(*keenable.fetch_request(url, api_key))
        if answer.startswith("Error:"):
            return answer
        page = keenable.format_page(answer)
        if page.startswith("Error:"):
            return page
        return mark_untrusted(name, page, web_bytes(context))

    return Tool(
        str(frozen.get("tool_name") or "tool"),
        str(config.get("description") or ""),
        _keenable_schema(declared),
        run,
        writes=writes_of(NodeKind.KEENABLE_SEARCH, config),
    )


LOCAL_TOOLS[NodeKind.HTTP_TOOL] = build_http_tool
LOCAL_TOOLS[NodeKind.CODE_TOOL] = build_code_tool
LOCAL_TOOLS[NodeKind.POSTGRES_TOOL] = build_postgres_tool
LOCAL_TOOLS[NodeKind.SQLITE_TOOL] = build_sqlite_tool
LOCAL_TOOLS[NodeKind.HANDOVER_TOOL] = build_handover_tool
LOCAL_TOOLS[NodeKind.KEENABLE_SEARCH] = build_keenable_search_tool


_KEENABLE_API_URL = keenable.API_URL
