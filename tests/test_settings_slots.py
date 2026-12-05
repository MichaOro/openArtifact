"""The environment settings of distributions are a slot, and the keys of ``app_settings`` have a namespace (ADR-131, addendum 11)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_settings import BaseSettings, SettingsConfigDict

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.settings_keys import (
    SettingsKeyError,
    check_settings_key,
    personal_key,
    settings_key,
)
from openartifact.startup_findings import known_names, unknown_settings
from openartifact_core import (
    SETTINGS_SLOT,
    Distribution,
    DistributionContext,
    EnvSettings,
    SettingsError,
    claimed_names,
    format_tree,
    read_env_settings,
)
from openartifact_core.registry import new_registry


class NotesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_NOTES_", extra="ignore")

    folder: str = "notes"
    limit: int = 3
    secret_word: str = "hunter2"


def notes(model: type[BaseSettings] = NotesSettings) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(SETTINGS_SLOT, "notes", EnvSettings(model))

    return Distribution("notes", "1.0", register)


# ── the host stays as it was ─────────────────────────────────────────


def test_the_host_contributes_its_settings_and_its_names_stay_known() -> None:
    registry = build_core()
    (claim,) = [c for c in registry.contributions(SETTINGS_SLOT)]
    assert claim.distribution == "openartifact"
    assert claimed_names(registry) == known_names()  # nothing more, nothing less


def test_findings_with_only_the_host_are_the_same_with_and_without_the_registry() -> None:
    names = ["OPENARTIFACT_LOG_LEVLE", "OPENARTIFACT_PROT", "OPENARTIFACT_TAG", "OPENARTIFACT_X_Y"]
    assert unknown_settings(names, build_core()) == unknown_settings(names)


# ── a distribution with its own settings ─────────────────────────────


def test_the_names_a_distribution_claims_are_known_and_a_misspelled_one_is_still_found() -> None:
    registry = build_core([notes()])
    names = ["OPENARTIFACT_NOTES_FOLDER", "OPENARTIFACT_NOTES_LIMT", "OPENARTIFACT_NOTES_LIMIT"]
    assert [f.subject for f in unknown_settings(names)] == [
        "OPENARTIFACT_NOTES_FOLDER",
        "OPENARTIFACT_NOTES_LIMIT",
        "OPENARTIFACT_NOTES_LIMT",
    ]  # without the registry nothing of it is known
    found = unknown_settings(names, registry)
    assert [f.subject for f in found] == ["OPENARTIFACT_NOTES_LIMT"]
    assert found[0].suggestion == "OPENARTIFACT_NOTES_LIMIT"


def test_the_model_is_read_from_the_environment_once_at_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENARTIFACT_NOTES_LIMIT", "9")
    registry = build_core([notes()])
    read = read_env_settings(registry)
    assert read["notes"].limit == 9  # type: ignore[attr-defined]
    monkeypatch.setenv("OPENARTIFACT_NOTES_LIMIT", "11")
    assert read["notes"].limit == 9  # type: ignore[attr-defined]  # read once, not again
    assert set(read) == {"openartifact", "notes"}


def test_an_instance_that_exists_is_used_as_it_is() -> None:
    registry = build_core([notes()])
    mine = NotesSettings(limit=5)
    assert read_env_settings(registry, {"notes": mine})["notes"] is mine


def test_introspection_shows_the_names_of_the_fields_and_never_a_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENARTIFACT_NOTES_SECRET_WORD", "very-private-value")
    monkeypatch.setenv("OPENARTIFACT_API_TOKEN", "t" * 40)
    registry = build_core([notes()])
    read_env_settings(registry)
    described = registry.describe()
    by_name = {s["distribution"]: s for s in described["settings"]}
    assert by_name["notes"]["prefix"] == "OPENARTIFACT_NOTES_"
    assert by_name["notes"]["fields"] == ["folder", "limit", "secret_word"]
    assert by_name["openartifact"]["host"] is True
    text = format_tree(described) + str(described)
    assert "secret_word" in text
    assert "very-private-value" not in text
    assert "hunter2" not in text
    assert "t" * 40 not in text


# ── the rules ────────────────────────────────────────────────────────


class WrongPrefix(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOTES_")
    folder: str = ""


class Twin(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_NOTES_")
    folder: str = ""


def test_a_prefix_off_the_rule_is_refused() -> None:
    with pytest.raises(SettingsError, match="has to be 'OPENARTIFACT_NOTES_'"):
        claimed_names(build_core([notes(WrongPrefix)]))


def test_a_model_that_takes_the_prefix_of_another_distribution_is_refused() -> None:
    def other(ctx: DistributionContext) -> None:
        ctx.contribute(SETTINGS_SLOT, "other", EnvSettings(Twin))

    registry = build_core([notes(), Distribution("other", "1", other)])
    with pytest.raises(SettingsError, match="of other have the prefix 'OPENARTIFACT_NOTES_'"):
        claimed_names(registry)


def test_two_models_cannot_claim_one_name() -> None:
    class Shadow(BaseSettings):
        model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_")
        notes_folder: str = ""  # OPENARTIFACT_NOTES_FOLDER, which the notes claim

    def host(ctx: DistributionContext) -> None:
        ctx.contribute(SETTINGS_SLOT, "host2", EnvSettings(Shadow, host=True))

    registry = new_registry()
    from openartifact_core import load

    load(registry, [notes(), Distribution("host2", "1", host)])
    with pytest.raises(SettingsError, match="OPENARTIFACT_NOTES_FOLDER is claimed by"):
        claimed_names(registry)


def test_without_a_host_the_others_have_no_root() -> None:
    registry = new_registry()
    from openartifact_core import load

    load(registry, [notes()])
    with pytest.raises(SettingsError, match="need the host's"):
        claimed_names(registry)


def test_a_second_host_is_refused() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(SETTINGS_SLOT, "notes", EnvSettings(NotesSettings, host=True))

    registry = build_core([Distribution("notes", "1", register)])
    with pytest.raises(SettingsError, match="more than one host"):
        claimed_names(registry)


# ── the keys of app_settings ─────────────────────────────────────────


def test_distribution_0_keeps_its_keys() -> None:
    assert settings_key("openartifact", "max_concurrent_runs") == "max_concurrent_runs"
    assert check_settings_key("openartifact", "personal.theme") == "personal.theme"
    assert (
        personal_key("openartifact", "theme", "owner") == "personal.owner.theme"
    )  # per person since 0104 (add. 17)


def test_another_distribution_has_its_name_as_the_prefix() -> None:
    assert settings_key("notes", "limit") == "notes.limit"
    assert settings_key("notes", "notes.limit") == "notes.limit"
    assert personal_key("notes", "theme", "owner") == "notes.personal.owner.theme"
    assert check_settings_key("notes", "notes.limit") == "notes.limit"


@pytest.mark.parametrize("key", ["limit", "other.limit", "notes.", "personal.theme", "notesx.a"])
def test_a_key_of_another_distribution_outside_its_namespace_is_refused(key: str) -> None:
    with pytest.raises(SettingsKeyError, match=r"has to start with 'notes\.'"):
        check_settings_key("notes", key)


def test_an_empty_key_is_refused() -> None:
    with pytest.raises(SettingsKeyError, match="cannot be empty"):
        settings_key("notes", "")


def test_the_fake_distribution_stores_one_key_through_the_helper(tmp_path: Path) -> None:
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from openartifact.models.settings import AppSetting

    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    AppSetting.__table__.create(engine)  # type: ignore[attr-defined]
    with Session(engine) as session:
        session.add(AppSetting(key=settings_key("notes", "limit"), value="7"))
        session.add(AppSetting(key=settings_key("openartifact", "max_concurrent_runs"), value="2"))
        session.commit()
        keys = set(session.scalars(select(AppSetting.key)))
    assert keys == {"notes.limit", "max_concurrent_runs"}


def test_a_key_longer_than_the_column_is_refused() -> None:
    with pytest.raises(SettingsKeyError, match="longer than 64"):
        settings_key("notes", "x" * 60)


def test_the_application_reads_the_settings_of_a_distribution_and_knows_its_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unmigrated_settings: Settings
) -> None:
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes()])
    monkeypatch.setenv("OPENARTIFACT_NOTES_LIMIT", "4")
    app = _create_app(unmigrated_settings)
    assert app.state.env_settings["notes"].limit == 4
    assert app.state.env_settings["openartifact"] is unmigrated_settings
    names = ["OPENARTIFACT_NOTES_FOLDER"]
    assert unknown_settings(names, app.state.core) == []
