"""The handbook in the database (card #282, ADR-124 addendum): ``replace_all`` (atomic, with the index), the limits, the search over FTS5, the
empty table at the start of the application, the classification and the migration."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.config import Settings
from openartifact.engine.storage import DERIVED_TABLES, TECHNICAL_TABLES, VISIBLE_TABLES
from openartifact.handbook import store
from openartifact.handbook.index import Page
from openartifact.models import HandbookPage
from tests.helpers import alembic_config

META = store.SetMeta(source_version="1.2.0", source_ref="v1.2.0", fetched_at="2026-12-01 08:00:00")


def _page(
    id: str,
    title: str,
    text: str,
    summary: str = "A page.",
    order: int = 1,
    since: str = "0.1.0",
    tags: tuple[str, ...] = (),
) -> Page:
    return Page(
        id=id, title=title, summary=summary, order=order, since=since, until=None, text=text,
        file=f"{id}.md", tags=tags,
    )  # fmt: skip


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    return migrated_settings.data_dir / migrated_settings.database_filename


def _write(db: Path, pages: list[Page], meta: store.SetMeta = META) -> int:
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        return store.replace_all(conn, pages, meta)


def _ids(db: Path) -> list[str]:
    with closing(sqlite3.connect(db)) as conn:
        return [r[0] for r in conn.execute("SELECT id FROM handbook_pages ORDER BY id")]


def _indexed(db: Path, word: str) -> set[str]:
    with closing(sqlite3.connect(db)) as conn:
        return {
            r[0]
            for r in conn.execute(
                "SELECT p.id FROM handbook_fts JOIN handbook_pages p ON p.rowid = handbook_fts.rowid "
                "WHERE handbook_fts MATCH ?",
                (word,),
            )
        }


# ── replace_all ───────────────────────────────────────────────────────


def test_replace_all_writes_every_column_and_the_index(db: Path) -> None:
    page = _page(
        "pipelines",
        "Pipelines",
        "Stages hold actions.",
        "How pipelines work.",
        2,
        "0.1.0",
        ("core", "flow"),
    )
    assert _write(db, [page]) == 1
    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute("SELECT * FROM handbook_pages").fetchone()
    assert row == (
        "pipelines", "Pipelines", "How pipelines work.", 2, "0.1.0", None, '["core", "flow"]',
        "Stages hold actions.", "repository", "1.2.0", "v1.2.0", "2026-12-01 08:00:00",
        store.sha256_of("Stages hold actions."),
    )  # fmt: skip
    assert len(row[-1]) == 64
    assert _indexed(db, "stages") == {"pipelines"} and _indexed(db, "how") == {"pipelines"}


def test_a_page_without_tags_and_a_set_without_a_known_version_are_stored_as_null(db: Path) -> None:
    _write(db, [_page("a", "A", "text")], store.SetMeta(source_version=None, source_ref="main"))
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute(
            "SELECT tags, source_version, source_ref FROM handbook_pages"
        ).fetchone() == (
            None,
            None,
            "main",
        )
    assert store.DbHandbook(db).pages["a"].tags == ()


def test_replace_all_replaces_the_whole_set_and_the_index(db: Path) -> None:
    _write(db, [_page("a", "Alpha", "The zebra crosses."), _page("b", "Beta", "Stays? No.")])
    assert _indexed(db, "zebra") == {"a"}
    _write(db, [_page("a", "Alpha", "The giraffe crosses."), _page("c", "Gamma", "New page.")])
    assert _ids(db) == ["a", "c"]
    assert _indexed(db, "zebra") == set() and _indexed(db, "giraffe") == {"a"}
    assert _indexed(db, "stays") == set() and _indexed(db, "new") == {"c"}
    assert store.DbHandbook(db).pages["a"].text == "The giraffe crosses."


def test_a_failure_in_the_middle_leaves_the_old_set_and_its_index(db: Path) -> None:
    _write(db, [_page("old", "Old page", "The zebra crosses.")])
    broken = _page("broken", "Broken", "text")
    object.__setattr__(
        broken, "title", None
    )  # the NOT NULL column refuses it after the first page was written
    with (
        closing(sqlite3.connect(db, isolation_level=None)) as conn,
        pytest.raises(
            sqlite3.IntegrityError, match=r"NOT NULL constraint failed: handbook_pages\.title"
        ),
    ):
        store.replace_all(conn, [_page("new", "New page", "The giraffe crosses."), broken], META)
    assert _ids(db) == ["old"]
    assert _indexed(db, "zebra") == {"old"} and _indexed(db, "giraffe") == set()


def test_an_empty_set_empties_the_table(db: Path) -> None:
    _write(db, [_page("a", "A", "text")])
    assert _write(db, []) == 0
    assert _ids(db) == [] and store.DbHandbook(db).is_empty()


# ── the limits ────────────────────────────────────────────────────────


def test_a_page_over_512_kib_is_refused_and_nothing_is_written(db: Path) -> None:
    _write(db, [_page("keep", "Keep", "kept")])
    big = _page("big", "Big", "x" * (store.PAGE_MAX_BYTES + 1))
    with pytest.raises(
        store.HandbookStoreError,
        match=r"handbook page 'big' is 524289 bytes, over the limit of 524288 \(512 KiB\) a page",
    ):
        _write(db, [_page("ok", "Fine", "small"), big])
    assert _ids(db) == ["keep"]


def test_a_page_of_exactly_512_kib_is_written(db: Path) -> None:
    assert _write(db, [_page("edge", "Edge", "y" * store.PAGE_MAX_BYTES)]) == 1


def test_pages_over_16_mib_together_are_refused() -> None:
    pages = [_page(f"p{i}", "P", "z" * store.PAGE_MAX_BYTES) for i in range(33)]
    with pytest.raises(
        store.HandbookStoreError,
        match=r"pages are 17301504 bytes together, over the limit of 16777216 \(16 MiB\)",
    ):
        store.check_limits(pages)
    store.check_limits(pages[:32])


def test_the_size_counts_bytes_not_characters() -> None:
    with pytest.raises(
        store.HandbookStoreError, match=r"over the limit of 524288 .512 KiB. a page"
    ):
        store.check_limits([_page("wide", "W", "ä" * (store.PAGE_MAX_BYTES // 2 + 1))])


def test_a_repeated_id_is_refused() -> None:
    with pytest.raises(store.HandbookStoreError, match="handbook page id 'a' is there twice"):
        store.check_limits([_page("a", "A", "x"), _page("a", "B", "y")])


# ── the search ────────────────────────────────────────────────────────


@pytest.fixture
def handbook(db: Path) -> store.DbHandbook:
    _write(
        db,
        [
            _page("only-text", "Alpha notes", "Pipelines are built from stages. Nothing else."),
            _page("title-hit", "Pipelines", "A short chapter about boards."),
            _page("summary-hit", "Misc", "A short chapter about boards.", summary="All about pipelines."),
            _page("both-words", "Misc two", "Pipelines have stages. Stages have actions."),
            _page("one-word", "Misc three", "Pipelines only here, " + "filler " * 20),
            _page("none", "Quiet", "Nothing relevant."),
        ],
    )  # fmt: skip
    return store.DbHandbook(db)


def test_pages_with_every_word_come_before_pages_with_one_word(handbook: store.DbHandbook) -> None:
    ids = [p.id for p, _ in handbook.search("pipelines stages")]
    assert set(ids[:2]) == {"only-text", "both-words"}
    assert set(ids[2:]) == {"title-hit", "summary-hit", "one-word"}
    assert "none" not in ids


def test_the_title_weighs_more_than_the_summary_and_the_summary_more_than_the_text(
    handbook: store.DbHandbook,
) -> None:
    ids = [p.id for p, _ in handbook.search("pipelines")]
    assert ids[:2] == ["title-hit", "summary-hit"]
    assert set(ids) == {"title-hit", "summary-hit", "only-text", "both-words", "one-word"}


def test_the_search_matches_the_beginning_of_a_word_ignoring_case(
    handbook: store.DbHandbook,
) -> None:
    assert next(p.id for p, _ in handbook.search("PIPELINE")) == "title-hit"


def test_the_search_has_a_limit_an_excerpt_and_no_hit_for_nonsense(
    handbook: store.DbHandbook,
) -> None:
    [(page, excerpt)] = handbook.search("actions", 1)
    assert page.id == "both-words" and "Stages have actions" in excerpt
    assert handbook.search("zzzunknownzzz") == []
    assert handbook.search("!!! ???") == []
    assert len(handbook.search("pipelines", 2)) == 2


def test_a_query_with_fts_syntax_is_a_plain_search(handbook: store.DbHandbook) -> None:
    hits = [p.id for p, _ in handbook.search('pipelines" OR (NEAR')]
    assert hits[0] == "title-hit" and len(hits) == 5
    assert handbook.search('"*) NEAR(') == []


def test_the_pages_come_back_whole_in_order(db: Path) -> None:
    _write(db, [_page("b", "B", "t", order=2, tags=("x",)), _page("a", "A", "t", order=1)])
    pages = store.DbHandbook(db).pages
    assert list(pages) == ["a", "b"] and len(pages) == 2
    assert pages["b"].tags == ("x",) and pages["b"].order == 2 and pages["b"].summary == "A page."
    assert "zzz" not in pages


# ── the start of the application ──────────────────────────────────────


def test_the_application_starts_with_an_empty_table_and_the_tools_say_so(
    client: TestClient,
) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with closing(sqlite3.connect(settings.data_dir / settings.database_filename)) as conn:
        assert conn.execute("SELECT count(*) FROM handbook_pages").fetchone() == (0,)
    assert store.default_handbook() is None


def test_after_a_write_the_bound_handbook_is_there_at_once(client: TestClient) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    _write(settings.data_dir / settings.database_filename, [_page("a", "Alpha", "text")])
    handbook = store.default_handbook()
    assert handbook is not None and handbook.pages["a"].title == "Alpha"


# ── classification and migration ──────────────────────────────────────


def test_the_page_table_is_visible_and_its_index_is_derived() -> None:
    assert "handbook_pages" in VISIBLE_TABLES
    assert {"handbook_fts"} == DERIVED_TABLES
    assert not DERIVED_TABLES & (VISIBLE_TABLES | TECHNICAL_TABLES)
    assert HandbookPage.__tablename__ == "handbook_pages"


def test_every_table_of_a_migrated_database_is_classified(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    unclassified = {
        n
        for n in names - VISIBLE_TABLES - TECHNICAL_TABLES - DERIVED_TABLES
        if not any(n.startswith(d + "_") for d in DERIVED_TABLES)
    }
    assert unclassified == set()


def test_migration_0095_makes_the_table_and_the_index_with_guard_views_and_the_downgrade_drops_them(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    path = at_revision("0094")
    install_guard_views(path)
    with sqlite3.connect(path) as conn:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert views and "handbook_pages" not in tables, "the test has guard views installed"
    command.upgrade(alembic_config(), "0095")
    with sqlite3.connect(path) as conn:
        assert [r[1] for r in conn.execute("PRAGMA table_info(handbook_pages)")] == [
            "id", "title", "summary", "order_no", "since", "until", "tags", "text", "source",
            "source_version", "source_ref", "fetched_at", "sha256",
        ]  # fmt: skip
        assert [r[1] for r in conn.execute("PRAGMA table_info(handbook_pages)") if r[5]] == ["id"]
        assert conn.execute("SELECT count(*) FROM handbook_pages").fetchone() == (0,)
        insert = (
            "INSERT INTO handbook_pages VALUES ('a', 'A', 'S', 1, '0.1.0', NULL, NULL, 't', 'repository', NULL, "
            "'main', '2026-12-01 08:00:00', 'abc')"
        )
        conn.execute(insert)
        with pytest.raises(
            sqlite3.IntegrityError, match=r"UNIQUE constraint failed: handbook_pages\.id"
        ):
            conn.execute(insert)
        conn.execute(
            "INSERT INTO handbook_fts(rowid, title, summary, text) VALUES (1, 'A', 'S', 'findable')"
        )
        assert conn.execute(
            "SELECT rowid FROM handbook_fts WHERE handbook_fts MATCH 'findable'"
        ).fetchall() == [(1,)]
        assert views <= {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
    command.downgrade(alembic_config(), "0094")
    with sqlite3.connect(path) as conn:
        left = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not {n for n in left if n.startswith("handbook_")}
    command.upgrade(alembic_config(), "head")


def test_the_fts5_index_is_available_in_this_sqlite() -> None:
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(a)")
