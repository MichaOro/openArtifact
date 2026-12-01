"""The handbook in the database (card #282, ADR-124 addendum): the pages in ``handbook_pages``, the full-text index ``handbook_fts`` (FTS5)
kept in step by the same code, and :class:`DbHandbook`, which ``search_docs`` and ``read_doc`` read through.

The only writer is :func:`replace_all`: it checks the limits (a page 512 KiB, all pages 16 MiB) first, then replaces the whole set and the
index in **one transaction**, so either every new page is there or the old set stays. The manual sync from the repository (card #283)
calls it. Nothing is written at the start of the application and nothing ships in the image: until the user has updated the handbook the
table is empty and the tools say so (:data:`NOT_LOADED`).

Reads and writes use a short ``sqlite3`` connection to the database file (the pattern of ``engine/guard_views.py``); the index is small and
the queries take milliseconds.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from openartifact.handbook.index import _WORD, HandbookError, Page, _excerpt

#: The only source today; the column stays for another one later.
SOURCE = "repository"

#: The most bytes (UTF-8) of the text of one page, and of all pages.
PAGE_MAX_BYTES = 512 * 1024
SET_MAX_BYTES = 16 * 1024 * 1024

#: ``bm25`` column weights: a word of the title weighs ten times, one of the summary five times a word of the text.
TITLE_WEIGHT = 10.0
SUMMARY_WEIGHT = 5.0
TEXT_WEIGHT = 1.0

#: What the tools say while the table is empty.
NOT_LOADED = "The handbook has not been loaded yet: the user updates it in Personal > Assistant."


class HandbookStoreError(ValueError):
    """Pages that may not be written (a limit, a repeated id)."""


@dataclass(frozen=True)
class SetMeta:
    """Where a set of pages comes from: ``source_version`` is the ``handbook_version`` of the page ``index`` (may be unknown), ``source_ref``
    the branch or tag it was fetched from."""

    source_version: str | None
    source_ref: str
    source: str = SOURCE
    fetched_at: str | None = None


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")


def check_limits(pages: Sequence[Page]) -> None:
    """Raise :class:`HandbookStoreError` for a repeated id, a page over 512 KiB or pages over 16 MiB together (UTF-8 bytes of the texts)."""
    seen: set[str] = set()
    total = 0
    for page in pages:
        if page.id in seen:
            raise HandbookStoreError(f"handbook page id '{page.id}' is there twice")
        seen.add(page.id)
        size = len(page.text.encode("utf-8"))
        if size > PAGE_MAX_BYTES:
            raise HandbookStoreError(
                f"handbook page '{page.id}' is {size} bytes, over the limit of {PAGE_MAX_BYTES} (512 KiB) a page"
            )
        total += size
    if total > SET_MAX_BYTES:
        raise HandbookStoreError(
            f"the handbook pages are {total} bytes together, over the limit of {SET_MAX_BYTES} (16 MiB)"
        )


def replace_all(conn: sqlite3.Connection, pages: Sequence[Page], meta: SetMeta) -> int:
    """Make the handbook exactly ``pages``, from ``meta``'s source: the old pages and their index entries go and the new ones come, in one
    transaction (a failure rolls back and the old set stays). The limits are checked first. Returns the number of pages written.
    ``conn`` must not be inside a transaction (open it with ``isolation_level=None``)."""
    check_limits(pages)
    stamp = meta.fetched_at or _now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO handbook_fts(handbook_fts) VALUES ('delete-all')")
        conn.execute("DELETE FROM handbook_pages")
        for page in pages:
            cursor = conn.execute(
                "INSERT INTO handbook_pages (id, title, summary, order_no, since, until, tags, text, source, source_version, "
                "source_ref, fetched_at, sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    page.id,
                    page.title,
                    page.summary,
                    page.order,
                    page.since,
                    page.until,
                    json.dumps(list(page.tags)) if page.tags else None,
                    page.text,
                    meta.source,
                    meta.source_version,
                    meta.source_ref,
                    stamp,
                    sha256_of(page.text),
                ),
            )
            conn.execute(
                "INSERT INTO handbook_fts(rowid, title, summary, text) VALUES (?, ?, ?, ?)",
                (cursor.lastrowid, page.title, page.summary, page.text),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return len(pages)


def _fts_query(words: list[str], joiner: str) -> str:
    """Every word as a quoted prefix term (``"list"*`` finds list, lists, listing), joined by ``AND`` or ``OR``."""
    return f" {joiner} ".join(f'"{word}"*' for word in words)


_COLUMNS = "id, title, summary, order_no, since, until, tags, text"


def _page(row: Sequence[object]) -> Page:
    tags = json.loads(str(row[6])) if row[6] else []
    return Page(
        id=str(row[0]),
        title=str(row[1]),
        summary=str(row[2]),
        order=int(str(row[3])),
        since=str(row[4]),
        until=None if row[5] is None else str(row[5]),
        text=str(row[7]),
        file=f"{row[0]}.md",
        tags=tuple(tags),
    )


class _Pages(Mapping[str, Page]):
    """The pages by id, read from the table at each access (so a new set counts at once)."""

    def __init__(self, store: DbHandbook) -> None:
        self._store = store

    def __getitem__(self, key: str) -> Page:
        with self._store.connect() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM handbook_pages WHERE id = ?", (key,)
            ).fetchone()
        if row is None:
            raise KeyError(key)
        return _page(row)

    def __iter__(self) -> Iterator[str]:
        with self._store.connect() as conn:
            ids = [
                r[0] for r in conn.execute("SELECT id FROM handbook_pages ORDER BY order_no, id")
            ]
        return iter(ids)

    def __len__(self) -> int:
        with self._store.connect() as conn:
            return int(conn.execute("SELECT count(*) FROM handbook_pages").fetchone()[0])


class DbHandbook:
    """The handbook read from the table: ``pages`` by id and ``search``."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def connect(self) -> closing[sqlite3.Connection]:
        return closing(sqlite3.connect(self.db_path, timeout=30))

    @property
    def pages(self) -> Mapping[str, Page]:
        return _Pages(self)

    def is_empty(self) -> bool:
        """True when the table is missing or has no page."""
        try:
            return len(_Pages(self)) == 0
        except sqlite3.Error:
            return True

    def search(self, query: str, limit: int = 5) -> list[tuple[Page, str]]:
        """The pages that hold a word of ``query`` (beginning of a word, case and accents do not matter), best first, each with a short
        excerpt around the first hit. The pages that hold every word come first, then those that hold some; within each group ``bm25``
        orders them with the title weighing most, then the summary, then the text (the id breaks a tie)."""
        words = list(dict.fromkeys(w.casefold() for w in _WORD.findall(query)))
        if not words:
            return []
        select = (
            "SELECT p.id, p.title, p.summary, p.order_no, p.since, p.until, p.tags, p.text FROM handbook_fts "
            "JOIN handbook_pages p ON p.rowid = handbook_fts.rowid WHERE handbook_fts MATCH ? "
            f"ORDER BY bm25(handbook_fts, {TITLE_WEIGHT}, {SUMMARY_WEIGHT}, {TEXT_WEIGHT}), p.id LIMIT ?"
        )
        found: dict[str, tuple[Page, list[str]]] = {}
        with self.connect() as conn:
            for joiner in ("AND", "OR") if len(words) > 1 else ("AND",):
                if len(found) >= limit:
                    break
                for row in conn.execute(select, (_fts_query(words, joiner), limit)):
                    if row[0] not in found:
                        folded = f"{row[1]} {row[2]} {row[7]}".casefold()
                        found[row[0]] = (_page(row), [w for w in words if w in folded])
        return [
            (page, _excerpt(page.text, present)) for page, present in list(found.values())[:limit]
        ]


#: The database the tools read the handbook from; set by the application at its start (``None``: no handbook).
_bound: DbHandbook | None = None


def bind(db_path: Path | None) -> None:
    """Make ``search_docs`` and ``read_doc`` read the handbook from the database at ``db_path`` (``None``: none)."""
    global _bound
    _bound = DbHandbook(db_path) if db_path is not None else None


def default_handbook() -> DbHandbook | None:
    """The handbook of the database, or ``None`` while none is bound or the table is empty or missing (the tools then say
    :data:`NOT_LOADED`)."""
    if _bound is None or _bound.is_empty():
        return None
    return _bound


def loaded_meta() -> SetMeta | None:
    """Where the stored set comes from (``source_version``, ``source_ref``, ``fetched_at``; every page of a set carries the same), or ``None``
    while none is bound or the table is empty or missing (card #284: the one reader of it for a tool)."""
    if _bound is None:
        return None
    try:
        with _bound.connect() as conn:
            row = conn.execute(
                "SELECT source_version, source_ref, fetched_at, source FROM handbook_pages ORDER BY order_no, id LIMIT 1"
            ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    return SetMeta(
        source_version=None if row[0] is None else str(row[0]),
        source_ref=str(row[1]),
        fetched_at=None if row[2] is None else str(row[2]),
        source=str(row[3]),
    )


__all__ = [
    "NOT_LOADED",
    "PAGE_MAX_BYTES",
    "SET_MAX_BYTES",
    "DbHandbook",
    "HandbookError",
    "HandbookStoreError",
    "SetMeta",
    "bind",
    "check_limits",
    "default_handbook",
    "loaded_meta",
    "replace_all",
    "sha256_of",
]
