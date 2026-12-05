"""The naming rules of distributions (ADR-131, addendum 13): a name matches ``[a-z][a-z0-9-]{0,31}`` and is not
one of the key spaces distribution 0 keeps in ``app_settings``; the tables of a foreign migration chain start with ``<name>_``."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import Column, MetaData, String, Table

from openartifact.distribution import DISTRIBUTION, NAME, RESERVED_KEY_SPACES, build_core
from openartifact_core import (
    MIGRATIONS_SLOT,
    Chain,
    Distribution,
    DistributionContext,
    MigrationError,
    Registry,
    new_registry,
)
from openartifact_core.loader import load
from openartifact_core.migrate import chains_of, table_prefix


def nothing(ctx: DistributionContext) -> None:
    return None


def refusals(*names: str) -> dict[str, str]:
    registry = build_core([Distribution(n, "1", nothing) for n in names])
    return {r.name: r.reason for r in registry.refused}


@pytest.mark.parametrize("name", ["notes", "a", "my-notes", "n2", "a" * 32, NAME])
def test_a_good_name_loads(name: str) -> None:
    registry = build_core([Distribution(name, "1", nothing)]) if name != NAME else build_core()
    assert name in {loaded.name for loaded in registry.loaded}
    assert registry.refused == []


@pytest.mark.parametrize(
    "name", ["Notes", "1notes", "-notes", "my_notes", "my.notes", "a" * 33, "no tes", "nötes"]
)
def test_a_name_off_the_pattern_is_refused_with_a_sentence(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="openartifact_core.loader"):
        reasons = refusals(name)
    assert "[a-z][a-z0-9-]{0,31}" in reasons[name]
    assert any(f"distribution {name!r} refused" in r.getMessage() for r in caplog.records)


def test_a_name_of_a_key_space_of_distribution_0_is_refused(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert "personal" in RESERVED_KEY_SPACES
    with caplog.at_level(logging.WARNING, logger="openartifact_core.loader"):
        reasons = refusals(*RESERVED_KEY_SPACES)
    assert set(reasons) == set(RESERVED_KEY_SPACES)
    assert all("keeps it for its own keys" in reason for reason in reasons.values())
    assert any("'personal' refused" in r.getMessage() for r in caplog.records)


def test_the_core_alone_has_no_reserved_names() -> None:
    registry = new_registry()
    load(registry, [Distribution("personal", "1", nothing)])
    assert [loaded.name for loaded in registry.loaded] == ["personal"]


def test_the_reserved_spaces_cover_the_keys_distribution_0_stores() -> None:
    from openartifact.assistant import config
    from openartifact.engine import retention, stop_switch
    from openartifact.tasks import card_rules, sorting, states
    from openartifact.ui import layout

    keys = [
        config.KEY,
        retention.KEY,
        stop_switch.KEY,
        card_rules.KEY,
        sorting.SETTING_KEY,
        states.TITLE_KEY,
        layout.KEY,
        "personal.theme",
        "run.max_steps",
    ]
    assert {k.split(".")[0] for k in keys} <= set(RESERVED_KEY_SPACES)


# ── the tables of a foreign chain ──


def registry_with(chain: Chain, name: str = "extra-notes") -> Registry:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(MIGRATIONS_SLOT, chain.name, chain, order=200)

    registry = new_registry()
    load(registry, [DISTRIBUTION, Distribution(name, "0", register, needs=(NAME,))])
    return registry


def chain_of_tables(tmp_path: Path, *tables: str) -> Chain:
    metadata = MetaData()
    for table in tables:
        Table(table, metadata, Column("id", String(36), primary_key=True))
    return Chain("c", tmp_path, "version_c", metadata, needs=(NAME,))


def test_the_prefix_is_the_name_with_underscores() -> None:
    assert table_prefix("extra-notes") == "extra_notes_"
    assert table_prefix("notes") == "notes_"


def test_a_foreign_chain_with_prefixed_tables_is_accepted(tmp_path: Path) -> None:
    chain = chain_of_tables(tmp_path, "extra_notes_item", "extra_notes_tag")
    registry = registry_with(chain)
    assert [c.name for _, c in chains_of(registry)] == [NAME, "c"]


def test_a_foreign_chain_with_a_table_without_the_prefix_is_refused_before_it_runs(
    tmp_path: Path,
) -> None:
    chain = chain_of_tables(tmp_path, "extra_notes_item", "tasks", "extra_item")
    with pytest.raises(
        MigrationError, match=r"do not start with 'extra_notes_': extra_item, tasks"
    ):
        chains_of(registry_with(chain))


def test_distribution_0_keeps_its_tables_without_a_prefix() -> None:
    (_, chain) = chains_of(build_core())[0]
    tables = set(chain.metadata.tables)
    assert "tasks" in tables and not any(t.startswith("openartifact_") for t in tables)
