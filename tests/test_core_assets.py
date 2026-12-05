"""The assets of distributions (ADR-131, addendum 3): translations, templates and static files that distributions bring
through the slots ``assets.locales``, ``assets.templates`` and ``assets.static``, merged by the core in a fixed order."""

from __future__ import annotations

import json
import logging
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.templating import Jinja2Templates

from openartifact import i18n
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact.web.assets import AssetsError, install_assets, static_files
from openartifact_core import (
    LOCALES_SLOT,
    STATIC_SLOT,
    TEMPLATES_SLOT,
    Distribution,
    DistributionContext,
    contribute_assets,
    directories,
    load,
    merge_locales,
    new_registry,
)
from openartifact_core.assets import owners_first, read_locales, shadowed_files

PACKAGE = Path(__file__).parent.parent / "openartifact"


def write(directory: Path, name: str, data: object) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(
        data if isinstance(data, str) else json.dumps(data), encoding="utf-8"
    )


def extra(name: str, root: Path, *, order: int = 1000, **dirs: str) -> Distribution:
    """A distribution that contributes ``root / <dir>`` for each of locales, templates, static it is given."""

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, order=order, **{k: root / v for k, v in dirs.items()})

    return Distribution(name=name, version="1", register=register)


@pytest.fixture(autouse=True)
def _forget_installed_texts() -> Generator[None, None, None]:
    yield
    i18n.reload()


# ── translations ──


def test_the_slots_are_the_cores_and_distribution_0_fills_all_three() -> None:
    registry = build_core()
    described = {s["name"]: s for s in registry.describe()["slots"]}
    for slot in (LOCALES_SLOT, TEMPLATES_SLOT, STATIC_SLOT):
        assert described[slot]["owner"] == "core"
        assert [
            (c["key"], c["distribution"], c["order"]) for c in described[slot]["contributions"]
        ] == [("openartifact", "openartifact", 100)]
    assert directories(registry, LOCALES_SLOT) == [("openartifact", PACKAGE / "i18n" / "locales")]
    assert directories(registry, TEMPLATES_SLOT) == [("openartifact", PACKAGE / "templates")]
    assert directories(registry, STATIC_SLOT) == [("openartifact", PACKAGE / "static")]


def test_two_distributions_translations_are_the_union(tmp_path: Path) -> None:
    write(tmp_path / "a", "en.json", {"_name": "English", "a.one": "A1"})
    write(tmp_path / "a", "de.json", {"_name": "Deutsch", "a.one": "A1 de"})
    write(tmp_path / "b", "en.json", {"_name": "English B", "b.one": "B1"})
    write(tmp_path / "b", "fr.json", {"_name": "Francais", "b.one": "B1 fr"})
    merged = merge_locales([("a", tmp_path / "a"), ("b", tmp_path / "b")])
    assert merged.refused == {}
    assert merged.messages["en"] == {
        "_name": "English",
        "a.one": "A1",
        "b.one": "B1",
    }  # the earlier _name stays
    assert merged.messages["de"] == {"_name": "Deutsch", "a.one": "A1 de"}
    assert merged.messages["fr"] == {"_name": "Francais", "b.one": "B1 fr"}


def test_a_key_two_distributions_define_refuses_the_later_one_with_a_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write(tmp_path / "a", "en.json", {"shared.key": "from a", "a.only": "a"})
    write(tmp_path / "b", "en.json", {"b.first": "b", "shared.key": "from b"})
    write(tmp_path / "b", "de.json", {"b.first": "b de"})
    with caplog.at_level(logging.ERROR, logger="openartifact_core.assets"):
        merged = merge_locales([("a", tmp_path / "a"), ("b", tmp_path / "b")])
    assert merged.messages == {
        "en": {"shared.key": "from a", "a.only": "a"}
    }  # nothing of b, in no language
    assert "shared.key (a)" in merged.refused["b"]
    assert set(merged.refused) == {"b"}
    assert "translations of 'b' refused" in caplog.text and "shared.key" in caplog.text


def test_the_owners_decide_who_is_refused_not_the_order_of_the_slot(tmp_path: Path) -> None:
    write(tmp_path / "z", "en.json", {"shared.key": "z"})
    write(tmp_path / "a", "en.json", {"shared.key": "a"})
    registry = new_registry()
    load(registry, [extra("a", tmp_path, locales="a"), extra("z", tmp_path, order=10, locales="z")])
    assert [n for n, _ in directories(registry, LOCALES_SLOT)] == [
        "z",
        "a",
    ]  # z has the smaller number
    merged = merge_locales(owners_first(registry, directories(registry, LOCALES_SLOT), host="host"))
    assert merged.messages["en"]["shared.key"] == "a" and set(merged.refused) == {"z"}


def test_an_unreadable_locale_refuses_only_that_distributions_texts(tmp_path: Path) -> None:
    write(tmp_path / "a", "en.json", {"a.one": "A"})
    write(tmp_path / "b", "en.json", '{"b.one": 3}')
    write(tmp_path / "c", "en.json", "not json")
    merged = merge_locales([("a", tmp_path / "a"), ("b", tmp_path / "b"), ("c", tmp_path / "c")])
    assert merged.messages == {"en": {"a.one": "A"}}
    assert "flat object of text" in merged.refused["b"]
    assert "cannot be read" in merged.refused["c"]
    with pytest.raises(ValueError, match="flat object of text"):
        read_locales(tmp_path / "b")


def test_a_file_that_is_no_language_is_not_one(tmp_path: Path) -> None:
    write(tmp_path / "a", "en.json", {"a": "A"})
    write(tmp_path / "a", "not a language.json", {"x": "X"})
    assert list(read_locales(tmp_path / "a")) == ["en"]


def test_the_installed_dictionary_serves_t_languages_and_messages(tmp_path: Path) -> None:
    write(tmp_path / "a", "en.json", {"_name": "English", "a.one": "A {n}"})
    write(tmp_path / "b", "en.json", {"b.one": "B"})
    write(tmp_path / "b", "de.json", {"_name": "Deutsch", "b.one": "B de"})
    i18n.install(merge_locales([("a", tmp_path / "a"), ("b", tmp_path / "b")]).messages)
    assert i18n.languages() == ["en", "de"]
    assert (
        i18n.t("a.one", "de", n=3) == "A 3"
    )  # German falls back to the English text of another distribution
    assert i18n.t("b.one", "de") == "B de"
    assert i18n.messages("de") == {"a.one": "A {n}", "b.one": "B de"}
    assert i18n.language_name("de") == "Deutsch"
    i18n.reload()
    assert (
        i18n.t("b.one", "de") == "b.one"
    )  # the installed texts are gone, the files of the package are back


# ── templates and static files ──


def test_shadowed_files_name_the_winner_and_the_loser(tmp_path: Path) -> None:
    for d, names in (("a", ["x.html", "sub/y.html"]), ("b", ["x.html", "z.html", "sub/y.html"])):
        for n in names:
            write(tmp_path / d / Path(n).parent, Path(n).name, d)
    found = shadowed_files([("a", tmp_path / "a"), ("b", tmp_path / "b"), ("c", tmp_path / "none")])
    assert found == [("sub/y.html", "a", "b"), ("x.html", "a", "b")]


def test_templates_come_from_every_distribution_and_a_path_of_another_refuses_the_later(
    tmp_path: Path,
) -> None:
    write(tmp_path / "e" / "t", "extra_only.html", "extra {{ 1 + 1 }}")
    registry = build_core([extra("notes", tmp_path / "e", templates="t")])
    templates = Jinja2Templates(directory=str(PACKAGE / "templates"))
    install_assets(registry, templates)
    assert templates.get_template("extra_only.html").render() == "extra 2"
    source = templates.env.loader.get_source(templates.env, "index.html")[0]  # type: ignore[union-attr]
    assert source == (PACKAGE / "templates" / "index.html").read_text()
    write(tmp_path / "e" / "t", "index.html", "extra index")
    with pytest.raises(
        AssetsError, match=r"the template 'index\.html' is one of openartifact"
    ) as refused:
        install_assets(build_core([extra("notes", tmp_path / "e", templates="t")]), templates)
    assert refused.value.distribution == "notes"


def test_static_files_are_served_over_the_directories_in_order(tmp_path: Path) -> None:
    write(tmp_path / "e" / "s" / "notes", "n.js", "export const n = 1;\n")
    registry = build_core([extra("notes", tmp_path / "e", static="s")])
    app = FastAPI()
    mount = static_files(
        install_assets(registry, Jinja2Templates(directory=str(PACKAGE / "templates")))
    )
    assert mount is not None
    app.mount("/static", mount)
    client = TestClient(app)
    own = client.get("/static/notes/n.js")
    assert own.status_code == 200 and own.text == "export const n = 1;\n"
    assert own.headers["cache-control"] == "no-cache"
    first = client.get("/static/css/base.css")  # a file of distribution 0 through the same mount
    assert first.content == (PACKAGE / "static" / "css" / "base.css").read_bytes()
    assert client.get("/static/js/main.js").status_code == 200
    assert client.get("/static/nope.js").status_code == 404
    assert client.get("/static/%2e%2e/templates/base.html").status_code == 404
    assert client.get("/static/notes/../../x").status_code == 404


def test_no_static_directory_means_no_mount() -> None:
    assert static_files([]) is None


def test_the_order_is_the_same_whatever_the_order_of_discovery(tmp_path: Path) -> None:
    dists = [extra(n, tmp_path, locales=n) for n in ("m", "k", "q")]
    for n in ("m", "k", "q"):
        write(tmp_path / n, "en.json", {f"{n}.key": n})
    one = build_core(dists)
    two = build_core(list(reversed(dists)))
    assert directories(one, LOCALES_SLOT) == directories(two, LOCALES_SLOT)
    assert [n for n, _ in directories(one, LOCALES_SLOT)] == ["openartifact", "k", "m", "q"]
    assert DISTRIBUTION.name == "openartifact"
