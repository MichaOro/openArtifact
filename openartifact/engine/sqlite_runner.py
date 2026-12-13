"""Runs one read-only SQL statement on a SQLite database of the application for the SQLite node and the SQLite Tool (ADR-068).

The node is for guard actions (a guard that judges the health of a run, or any action that needs to read data of the
application). It never writes, and what it may read is decided by SQLite itself, not by looking at the text of the statement:

* the file is opened read-only (``mode=ro``) and ``query_only`` is on, so a change is refused by the engine;
* an **authorizer** answers every step the engine takes while it prepares the statement: a ``SELECT`` is fine; ``INSERT``,
  ``UPDATE``, ``DELETE``, ``CREATE``, ``DROP``, ``ATTACH``, ``PRAGMA``, a transaction, ... are refused; ``load_extension`` and the
  like are refused as functions;
* a table is read **only through the views a data source lists** (``v_guard_*`` for the application's own database: a stable,
  documented interface without sensitive columns). A statement that names a table directly is refused, and so is a view that is
  not listed;
* on top of that sits a fixed **floor** that no setting can lift: tables whose name says secret, credential, token, provider or
  setting, and columns that hold a password, a key or a hash, can never be read, not even through a view. The author may block
  more (``table`` or ``table.column``), never fewer;
* the listed views are read through **a layer made for this one connection** (:func:`expose`): the definition of each view is made again
  in the temporary schema under a name nobody can guess (``internal``) and the view the statement names is a thin view over that.
  What a view reads inside is allowed only inside those internal views. A ``WITH`` that carries the name of a listed view hides the
  name, not the internal view: what it reads is reported with the name of the listed view, which is allowed to read nothing inside, so
  ``WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) ...`` is refused by the engine. (SQLite reports the reads of a
  ``WITH`` just like those of a view of the same name; before this layer, the check ``what a view reads inside`` could not tell them
  apart: ADR-068, addendum of card #431.) The real views of the file (``main.<view>``) are not readable from a statement;
* one statement only, values travel as parameters (``?1``, ``?2``, ...), a time limit (the engine is interrupted), a row limit and a
  byte limit.

Data sources are registered by name (:func:`register`); there is no way to name a file in a node. The application registers its own
(``app``); an extension registers more, each with its own list of readable views and its own denials.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from openartifact.engine.context import WHOLE_VALUE_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.limits import whole_value_bytes
from openartifact.engine.postgres_runner import QueryResult
from openartifact.engine.results import NodeResult, failed

#: What the node keeps of a result: what a run keeps whole (ADR-142, second pass; the run context holds 64 KiB in all, a result over it is kept beside the context
#: and read whole from the step, ADR-174, and it was 48 KiB). A result with more rows says ``truncated``.
#: The value at the default size: the node reads the size of a value kept whole in effect, ``whole_value_bytes()`` (in a run the one the execution froze, ADR-178).
RESULT_LIMIT_BYTES = WHOLE_VALUE_LIMIT_BYTES
#: The first row of a result is kept whole whatever the byte limit says, up to this (characters as JSON): a row with a content text of 100,000 characters
#: (a card body, a comment) must be readable, and without it the result was empty and only said ``truncated``. A bigger first row fails and says so.
FIRST_ROW_LIMIT_CHARS = 1024 * 1024
#: The floor: tables and columns that are never readable, whatever a data source or a node says.
FLOOR_TABLE = re.compile(
    r"secret|credential|token|provider|setting|password|session|security", re.IGNORECASE
)
FLOOR_COLUMN = re.compile(
    r"password|secret|api_?key|private_?key|token_hash|_hash$|^hash$", re.IGNORECASE
)
#: Functions of the engine that reach outside the statement.
DENIED_FUNCTIONS = frozenset({"load_extension", "fts3_tokenizer", "readfile", "writefile", "edit"})
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
APP_SOURCE = "app"
#: The data source that also reads the view of text from outside (``v_guard_outside_agent_content``): chosen by the author of the action.
APP_CONTENT_SOURCE = "app_content"


class SqliteError(Exception):
    """The statement could not be run; the message is safe to show. ``kind`` is the error kind of the node's failure (ADR-112)."""

    def __init__(self, message: str, kind: ErrorKind = "refused") -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


def _kind_of(error: SqliteError) -> ErrorKind:
    return error.kind


@dataclass(frozen=True)
class DataSource:
    """A SQLite database a node may read: where it is, and which views (or tables) a statement may read directly. What a view reads
    inside is allowed, except the floor and what ``denied`` names (``table`` or ``table.column``)."""

    name: str
    label: str
    path: Path
    readable: frozenset[str]
    denied: frozenset[str] = field(default_factory=frozenset)


def application_source(path: Path) -> DataSource:
    """The application's own database, read through the ``v_guard_*`` views (``engine/guard_views.py``)."""
    from openartifact.engine.guard_views import CONTENT_VIEWS, VIEWS

    return DataSource(APP_SOURCE, "Application data", path, frozenset(VIEWS) - CONTENT_VIEWS)


def content_source(path: Path) -> DataSource:
    """The same database with the views of **text from outside** too (what the agents wrote, their tool arguments and results, ADR-130)."""
    from openartifact.engine.guard_views import VIEWS

    return DataSource(
        APP_CONTENT_SOURCE, "Application data with the content of agents", path, frozenset(VIEWS)
    )


def blocked_names(text: str) -> frozenset[str]:
    """The names a node blocks, one per line: ``table`` or ``table.column`` (lowercase, as SQLite compares them)."""
    names: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        entry = line.strip()
        if not entry:
            continue
        table, dot, column = entry.partition(".")
        if not _NAME.fullmatch(table) or (dot and not _NAME.fullmatch(column)):
            raise SqliteError(
                f"Line {number} of the blocked list is not 'table' or 'table.column'",
                "invalid_input",
            )
        names.add(entry.lower())
    return frozenset(names)


def _is_denied(table: str, column: str | None, source: DataSource, blocked: frozenset[str]) -> bool:
    low_table, low_column = table.lower(), (column or "").lower()
    if FLOOR_TABLE.search(low_table) or (low_column and FLOOR_COLUMN.search(low_column)):
        return True
    denied = {name.lower() for name in source.denied} | blocked
    return low_table in denied or bool(low_column and f"{low_table}.{low_column}" in denied)


#: Table-valued functions that only read the text they are given.
TABLE_FUNCTIONS = frozenset({"json_each", "json_tree"})


_WORD = re.compile(r"[A-Za-z0-9_$\x80-\U0010ffff]+")


def _tokens(sql: str) -> list[tuple[str, str]]:
    """The tokens of a statement as SQLite reads them, enough to find a defined name: ``("word", text)``, ``("name", unquoted text)``
    for a quoted name or a string, ``("punct", char)``. Comments and white space are gone. A comment or a quote that is not closed
    runs to the end, as in SQLite."""
    out: list[tuple[str, str]] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in " \t\n\f\r":
            i += 1
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end + 1
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif c in "'\"`" or c == "[":
            close = "]" if c == "[" else c
            j, text = i + 1, []
            while j < n:
                if sql[j] == close:
                    if close != "]" and sql.startswith(close, j + 1):
                        text.append(close)
                        j += 2
                        continue
                    break
                text.append(sql[j])
                j += 1
            out.append(("name", "".join(text)))
            i = j + 1
        else:
            match = _WORD.match(sql, i)
            if match:
                out.append(("word", match.group()))
                i = match.end()
            else:
                out.append(("punct", c))
                i += 1
    return out


def shadowed_names(sql: str, names: Iterable[str]) -> list[str]:
    """The names in ``names`` (case does not matter) that the statement **defines** itself: a ``WITH`` (a common table expression:
    ``name [(columns)] AS [NOT] [MATERIALIZED] (``). Such a name hides the view of that name for the whole statement, and what it
    reads would count as what the view reads inside. Quoted names and strings, comments and white space between the parts are
    seen through; the name of a view as an alias (``FROM view AS r``) or in a string is not a definition."""
    wanted = {name.lower() for name in names}
    tokens = _tokens(sql)
    found: list[str] = []
    for index, (kind, text) in enumerate(tokens):
        if kind == "punct" or text.lower() not in wanted:
            continue
        rest = tokens[index + 1 :]
        if rest and rest[0] == ("punct", "("):
            defined = True  # a column list, as in ``name(a, b) AS (``
        elif rest and rest[0][0] == "word" and rest[0][1].lower() == "as" and len(rest) > 1:
            after = rest[1]
            defined = after == ("punct", "(") or (
                after[0] == "word" and after[1].lower() in ("materialized", "not")
            )
        else:
            defined = False
        if defined and text.lower() not in (f.lower() for f in found):
            found.append(text)
    return found


#: ``CREATE VIEW name [(columns)] AS select``, as SQLite keeps the text of a view.
_VIEW_NAME = r"""(?:"[^"]+"|`[^`]+`|\[[^\]]+\]|[^\s("`\[]+)"""
_VIEW_SQL = re.compile(
    rf"\s*CREATE\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?{_VIEW_NAME}\s*(\([^)]*\))?\s*AS\s+(.*)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class Layer:
    """The listed views as one connection reads them: ``facing`` maps the name of a listed view (lowercase) to its internal view, and
    ``reads`` holds, per internal view, the ``(table, column)`` pairs it reads inside (:func:`expose`)."""

    facing: Mapping[str, str] = field(default_factory=dict)
    reads: Mapping[str, frozenset[tuple[str, str]]] = field(default_factory=dict)

    @property
    def internal(self) -> frozenset[str]:
        return frozenset(self.facing.values())


def _recorder(view: str, seen: set[tuple[str, str]]) -> Callable[..., int]:
    def record(
        action: int, arg1: str | None, arg2: str | None, _db: str | None, inner: str | None
    ) -> int:
        if action == sqlite3.SQLITE_READ and arg1 and (inner or "").lower() == view:
            seen.add((arg1.lower(), (arg2 or "").lower()))
        return sqlite3.SQLITE_OK

    return record


def expose(conn: sqlite3.Connection, readable: frozenset[str]) -> Layer:
    """Make the listed views readable on this connection, **before** any statement of the node runs (the connection is still open for
    that; the file is read-only and stays so, the views are made in the temporary schema).

    Every listed view of the file is made again as an *internal* view under a name chosen now at random, and the listed name becomes a
    thin view over it. SQLite reports what a view reads inside with the name of the innermost view, and it reports the reads of a
    ``WITH`` that has the name of a view in just the same way, so the name is all the authorizer has: what an internal view reads is
    allowed for that internal name alone, which no statement can know. A ``WITH`` named like a listed view gets the name of the thin
    view, and that name is allowed to read nothing inside. What each internal view reads is found by preparing ``SELECT * FROM <view>``
    once with a recording authorizer, so it follows the definition in this very database. A listed name that is a table (or not
    there) is left as it is: a table is read directly, with the floor and the denials."""
    facing: dict[str, str] = {}
    reads: dict[str, frozenset[tuple[str, str]]] = {}
    for name in sorted(readable):
        row = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'view' AND name = ?1 COLLATE NOCASE",
            (name,),
        ).fetchone()
        if row is None:
            continue
        match = _VIEW_SQL.fullmatch(str(row[1] or ""))
        if match is None:
            raise SqliteError(
                f"The view '{name}' cannot be made ready for this node", "unavailable"
            )
        internal = f"i{secrets.token_hex(12)}"
        shown = str(row[0]).replace('"', '""')
        columns = match.group(1) or ""
        try:
            conn.execute(f'CREATE TEMP VIEW "{internal}"{columns} AS {match.group(2)}')
            conn.execute(f'CREATE TEMP VIEW "{shown}" AS SELECT * FROM temp."{internal}"')
            seen: set[tuple[str, str]] = set()
            conn.set_authorizer(_recorder(internal, seen))
            conn.execute(f'EXPLAIN SELECT * FROM temp."{shown}"').fetchall()
        except sqlite3.Error:
            # a listed view that cannot be made (a table of it is not there yet) reads nothing, and so is not readable
            conn.set_authorizer(None)
            for broken in (internal, shown):
                conn.execute(f'DROP VIEW IF EXISTS temp."{broken}"')
            continue
        finally:
            conn.set_authorizer(None)
        facing[str(row[0]).lower()] = internal
        reads[internal] = frozenset(seen)
    return Layer(facing, reads)


def make_authorizer(
    source: DataSource, blocked: frozenset[str], refused: list[str], layer: Layer | None = None
) -> Callable[..., int]:
    """The authorizer of one statement; what it refuses is noted in ``refused`` (names only) for the message. ``layer`` is what
    :func:`expose` made.

    A count (``count(*)``, ``EXISTS``) reads a table with no column: that is allowed for a table that is not denied, since it shows
    how many rows there are, never what is in them."""
    layer = layer or Layer()
    readable = {name.lower() for name in source.readable}
    internal = layer.internal

    def authorize(
        action: int, arg1: str | None, arg2: str | None, db: str | None, inner: str | None
    ) -> int:
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            if (arg2 or "").lower() in DENIED_FUNCTIONS:
                refused.append(f"the function {arg2}")
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and arg1:
            if db not in (None, "main", "temp"):
                refused.append(arg1)
                return sqlite3.SQLITE_DENY
            if _is_denied(arg1, arg2, source, blocked):
                refused.append(f"{arg1}.{arg2}" if arg2 and FLOOR_COLUMN.search(arg2) else arg1)
                return sqlite3.SQLITE_DENY
            table, column = arg1.lower(), (arg2 or "").lower()
            if not column:
                return sqlite3.SQLITE_OK  # a count: how many rows, not what is in them
            if table in layer.facing:
                if db == "temp":
                    return sqlite3.SQLITE_OK  # a listed view, as the connection made it
                refused.append(
                    arg1
                )  # the file's own view (``main.<view>``): its inside would be reported under its own name
                return sqlite3.SQLITE_DENY
            if table in internal:
                # only the listed view over it may read it (a statement does not know its name)
                if inner and layer.facing.get((inner or "").lower()) == table:
                    return sqlite3.SQLITE_OK
                refused.append(arg1)
                return sqlite3.SQLITE_DENY
            if table in readable or table in TABLE_FUNCTIONS:
                return (
                    sqlite3.SQLITE_OK
                )  # a listed table, or a function that reads the text it is given
            if inner and (table, column) in layer.reads.get(inner.lower(), frozenset()):
                return (
                    sqlite3.SQLITE_OK
                )  # what an internal view reads inside, and no more than its definition says
            refused.append(arg1)
            return sqlite3.SQLITE_DENY
        refused.append("a change or another kind of statement")
        return sqlite3.SQLITE_DENY

    return authorize


def _cell(value: Any) -> Any:
    return f"<{len(value)} bytes>" if isinstance(value, bytes) else value


def _unique(names: Sequence[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for name in names:
        count = seen.get(name, 0) + 1
        seen[name] = count
        out.append(name if count == 1 else f"{name}_{count}")
    return out


def query(
    source: DataSource,
    sql: str,
    values: Sequence[str] = (),
    *,
    blocked: frozenset[str] = frozenset(),
    timeout: float = 30.0,
    max_rows: int = 100,
    max_bytes: int | None = None,
) -> QueryResult:
    """One read-only statement on ``source`` (blocking: run it in a thread). :class:`SqliteError` with a safe message otherwise. ``max_bytes`` not
    given: the size of a value kept whole in effect (``asyncio.to_thread`` carries the run's frozen size into the thread, ADR-178)."""
    if max_bytes is None:
        max_bytes = whole_value_bytes()
    if not sql.strip():
        raise SqliteError("The query is empty", "invalid_input")
    uri = f"file:{quote(str(source.path))}?mode=ro"
    if (first := next(iter(_tokens(sql)), None)) and first[1].lower() == "explain":
        # the plan of a statement names the views of the layer (:func:`expose`), and the node has no use for it
        raise SqliteError(
            "Not allowed here: EXPLAIN is not available in this node", "permission_denied"
        )
    for name in shadowed_names(sql, source.readable):
        raise SqliteError(
            f"Not allowed here: '{name}' is named like a view of this data source; a WITH (or any name the statement defines) "
            "must have another name",
            "permission_denied",
        )
    refused: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        conn = sqlite3.connect(
            uri, uri=True, timeout=min(timeout, 5.0), check_same_thread=False, isolation_level=None
        )
    except sqlite3.Error:
        raise SqliteError(
            f"The data source '{source.name}' cannot be opened", "unavailable"
        ) from None
    try:
        layer = expose(conn, source.readable)
        conn.execute("PRAGMA query_only = ON")
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        conn.set_authorizer(make_authorizer(source, blocked, refused, layer))
        try:
            cursor = conn.execute(sql, tuple(values))
            names = _unique([d[0] for d in cursor.description or []])
            result = QueryResult(columns=names)
            size = 2
            while True:
                row = cursor.fetchone()
                if row is None:
                    break
                item = {name: _cell(cell) for name, cell in zip(names, row, strict=True)}
                cost = len(json.dumps(item, ensure_ascii=False, default=str).encode("utf-8")) + 2
                if len(result.rows) >= max_rows or (size + cost > max_bytes and result.rows):
                    result.truncated = True
                    break
                if cost > FIRST_ROW_LIMIT_CHARS and not result.rows:
                    raise SqliteError(
                        f"The first row is longer than {FIRST_ROW_LIMIT_CHARS:,} characters: select fewer or shorter columns",
                        "limit_reached",
                    )
                size += cost
                result.rows.append(item)
            result.row_count = len(result.rows)
            return result
        except sqlite3.ProgrammingError as error:
            if "one statement" in str(error):
                raise SqliteError("One statement only", "invalid_input") from None
            raise SqliteError(
                f"The statement is not valid ({error})"[:200], "invalid_input"
            ) from None
        except sqlite3.DatabaseError as error:
            text = str(error)
            if "not authorized" in text or refused:
                shown = ", ".join(dict.fromkeys(refused)) or "that"
                raise SqliteError(
                    f"Not allowed here: {shown} cannot be read or done by this node (read-only, only the listed views)",
                    "permission_denied",
                ) from None
            if "interrupted" in text:
                raise SqliteError(
                    f"The statement took longer than {timeout:g} s", "timeout"
                ) from None
            raise SqliteError(f"The statement failed ({text})"[:200]) from None
    finally:
        conn.close()


async def run_query(
    source: DataSource, sql: str, values: Sequence[str] = (), **limits: Any
) -> QueryResult:
    """:func:`query` in a thread, bounded in time (the engine is interrupted at the limit, the thread ends with it)."""
    timeout = float(limits.get("timeout", 30.0))
    try:
        async with asyncio.timeout(timeout + 5):
            return await asyncio.to_thread(query, source, sql, values, **limits)
    except TimeoutError:
        raise SqliteError(f"The statement took longer than {timeout:g} s", "timeout") from None


async def run_sqlite(
    config: Mapping[str, Any], sources: Mapping[str, DataSource], *, view: RunView | None = None
) -> NodeResult:
    """The SQLite node: its query with the values of its lines (references resolved here, then bound as parameters) on its data
    source; the rows are the node's data (``rows``) and, as JSON, its output."""
    started = time.monotonic()
    name = str(config.get("source") or APP_SOURCE)
    source = sources.get(name)
    if source is None:
        return failed(f"The data source '{name}' is not there", kind="not_found")
    try:
        values = [
            (view or RunView()).render(line)
            for line in str(config.get("values") or "").splitlines()
        ]
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    try:
        result = await run_query(
            source,
            str(config.get("query") or ""),
            values,
            blocked=blocked_names(str(config.get("blocked") or "")),
            timeout=float(config.get("timeout_seconds") or 30),
            max_rows=int(config.get("max_rows") or 100),
        )
    except SqliteError as error:
        return failed(str(error), kind=_kind_of(error), duration=time.monotonic() - started)
    return NodeResult(
        "pass",
        output=json.dumps(result.rows, ensure_ascii=False, default=str),
        data=result.to_data(),
        duration=time.monotonic() - started,
    )
