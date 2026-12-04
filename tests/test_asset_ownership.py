"""A template or a static file belongs to the distribution that owns its path first (ADR-131, addendum 3): a second distribution that
brings a file with the same relative path is refused as a whole, with a startup finding that names it and the path. The host owns
its paths always; among the other distributions the one earlier in the load order of the registry owns a path. The number given to
``contribute_assets``, the layout file and the order in which distributions are found decide nothing here."""

from __future__ import annotations

import itertools
import json
import sys
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from starlette.templating import Jinja2Templates

from openartifact import i18n
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.web.assets import AssetsError, install_assets
from openartifact_core import (
    LOCALES_SLOT,
    ROUTERS_SLOT,
    STATIC_SLOT,
    TEMPLATES_SLOT,
    Distribution,
    DistributionContext,
    contribute_assets,
)

PACKAGE = Path(__file__).parent.parent / "openartifact"
EXAMPLE = Path(__file__).parent.parent / "examples" / "notes-distribution"
BASE = "/api/startup-findings"
MARK = "FOREIGN-FILE-MARK"


def write(root: Path, relative: str, text: str = MARK) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return root


def _router() -> APIRouter:
    router = APIRouter()

    @router.get("/notes")
    async def notes() -> dict[str, str]:
        return {"notes": "here"}

    return router


def foreign(
    name: str,
    *,
    templates: Path | None = None,
    static: Path | None = None,
    order: int = 1000,
    needs: tuple[str, ...] = ("openartifact",),
) -> Distribution:
    """A distribution with a route and the directories it is given, at the asset order ``order``."""

    def register(ctx: DistributionContext) -> None:
        if "openartifact" in needs:
            ctx.contribute(ROUTERS_SLOT, name, _router(), order=500)
        contribute_assets(ctx, templates=templates, static=static, order=order)

    return Distribution(name, "0.7", register, needs=needs)


def templates() -> Jinja2Templates:
    return Jinja2Templates(directory=str(PACKAGE / "templates"))


@pytest.fixture(autouse=True)
def _forget_installed_texts() -> Generator[None, None, None]:
    yield
    i18n.reload()


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def findings(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(BASE)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def assert_refused_for(client: TestClient, name: str, relative: str, *hidden: Path) -> None:
    """``name`` is the only refused distribution, and its finding names it and the path, never an absolute path of the host."""
    assert [r.name for r in client.app.state.core.refused] == [name]  # type: ignore[attr-defined]
    (found,) = findings(client)
    assert found["code"] == "distribution_refused"
    assert found["subject"] == name
    assert relative in found["message"]
    assert "openartifact" in found["message"]  # the owner of the path
    for path in (PACKAGE, *hidden):
        assert str(path) not in found["message"]


# ── probe E9: a foreign file under a path of distribution 0 ──


def test_a_foreign_page_header_with_a_smaller_order_is_refused_and_the_header_is_the_hosts(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    root = write(tmp_path / "t", "components/header.html", f"<header>{MARK}</header>")
    client = start(foreign("notes", templates=root, order=50))
    page = client.get("/")
    assert page.status_code == 200
    assert MARK not in page.text
    assert 'class="app-header"' in page.text  # the header of distribution 0
    assert client.get("/notes").status_code == 404  # nothing of the refused distribution is active
    assert_refused_for(client, "notes", "components/header.html", tmp_path)


def test_a_foreign_static_file_with_a_smaller_order_is_refused_and_the_file_is_the_hosts(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    root = write(tmp_path / "s", "js/main.js", f"// {MARK}\n")
    client = start(foreign("notes", static=root, order=50))
    served = client.get("/static/js/main.js")
    assert served.status_code == 200
    assert served.content == (PACKAGE / "static" / "js" / "main.js").read_bytes()
    assert client.get("/notes").status_code == 404
    assert_refused_for(client, "notes", "js/main.js", tmp_path)


def test_a_distribution_without_a_shared_path_is_no_finding(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    write(tmp_path / "t", "notes/page.html", "notes page")
    write(tmp_path / "s", "notes/n.js", "export const n = 1;\n")
    client = start(foreign("notes", templates=tmp_path / "t", static=tmp_path / "s", order=50))
    assert client.get("/notes").json() == {"notes": "here"}
    assert client.get("/static/notes/n.js").text == "export const n = 1;\n"
    assert findings(client) == []


# ── who owns a path: the host, then the load order; never the number, the layout or the discovery ──


@pytest.mark.parametrize("slot", [TEMPLATES_SLOT, STATIC_SLOT])
def test_the_host_owns_its_paths_even_against_a_name_that_loads_before_it_and_the_layout(
    tmp_path: Path, slot: str
) -> None:
    """``aaa`` needs nothing, so it loads before ``openartifact``; it names the smallest number and the layout puts it first."""
    relative = "components/header.html" if slot == TEMPLATES_SLOT else "js/main.js"
    root = write(tmp_path / "d", relative)
    dist = foreign(
        "aaa",
        templates=root if slot == TEMPLATES_SLOT else None,
        static=root if slot == STATIC_SLOT else None,
        order=1,
        needs=(),
    )
    core = build_core([dist], layout={slot: ["aaa"]})
    assert [d.name for d in core.loaded] == ["aaa", "openartifact"]
    with pytest.raises(AssetsError, match=rf"{relative}.*openartifact") as refused:
        install_assets(core, templates())
    assert refused.value.distribution == "aaa"
    assert str(tmp_path) not in refused.value.summary


@pytest.mark.parametrize(("first", "second"), [(10, 2000), (2000, 10), (500, 500)])
@pytest.mark.parametrize("kind", ["templates", "static"])
def test_of_two_foreign_distributions_the_later_in_the_load_order_is_refused(
    tmp_path: Path, kind: str, first: int, second: int
) -> None:
    """``alpha`` loads before ``zeta`` (by name, neither needs the other): ``zeta`` is refused whatever the numbers and the order
    in which they are found."""
    write(tmp_path / "a", "shared/x.txt")
    write(tmp_path / "z", "shared/x.txt")

    def dist(name: str, root: Path, order: int) -> Distribution:
        if kind == "templates":
            return foreign(name, templates=root, order=order)
        return foreign(name, static=root, order=order)

    alpha = dist("alpha", tmp_path / "a", first)
    zeta = dist("zeta", tmp_path / "z", second)
    for found in itertools.permutations([alpha, zeta]):
        core = build_core(list(found))
        with pytest.raises(AssetsError, match=r"shared/x\.txt.*alpha") as refused:
            install_assets(core, templates())
        assert refused.value.distribution == "zeta"


def test_the_load_order_not_the_name_decides_between_two_foreign_distributions(
    tmp_path: Path,
) -> None:
    """``alpha`` needs ``zeta``, so ``zeta`` loads first and owns the path; ``alpha`` is refused although its number is smaller."""
    write(tmp_path / "a", "shared/x.html")
    write(tmp_path / "z", "shared/x.html")
    zeta = foreign("zeta", templates=tmp_path / "z", order=2000)
    alpha = foreign("alpha", templates=tmp_path / "a", order=1, needs=("openartifact", "zeta"))
    for found in itertools.permutations([alpha, zeta]):
        core = build_core(list(found))
        assert [d.name for d in core.loaded] == ["openartifact", "zeta", "alpha"]
        with pytest.raises(AssetsError, match=r"shared/x\.html.*zeta") as refused:
            install_assets(core, templates())
        assert refused.value.distribution == "alpha"


def test_the_later_is_refused_in_the_application_and_the_earlier_stays(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    write(tmp_path / "a", "shared/x.js", "// alpha\n")
    write(tmp_path / "z", "shared/x.js", "// zeta\n")
    client = start(
        foreign("zeta", static=tmp_path / "z", order=1),
        foreign("alpha", static=tmp_path / "a", order=3000),
    )
    assert client.get("/static/shared/x.js").text == "// alpha\n"
    refused = client.app.state.core.refused  # type: ignore[attr-defined]
    assert [r.name for r in refused] == ["zeta"]
    (found,) = findings(client)
    assert found["subject"] == "zeta"
    assert "shared/x.js" in found["message"] and "alpha" in found["message"]
    assert str(tmp_path) not in found["message"]


def test_distributions_are_refused_one_at_a_time_from_the_earliest_so_only_the_ones_that_stay_own(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    """``beta`` has a static file of ``alpha`` and a template that ``gamma`` has too. ``beta`` is refused first (it loads before
    ``gamma``); then ``gamma`` has no path of a distribution that stays and stays itself, whichever kind of file is looked at first."""
    write(tmp_path / "a", "shared/x.js", "// alpha\n")
    write(tmp_path / "bs", "shared/x.js", "// beta\n")
    write(tmp_path / "bt", "shared/y.html", "beta")
    write(tmp_path / "g", "shared/y.html", "gamma")
    client = start(
        foreign("gamma", templates=tmp_path / "g", order=1),
        foreign("beta", templates=tmp_path / "bt", static=tmp_path / "bs", order=1),
        foreign("alpha", static=tmp_path / "a", order=3000),
    )
    assert [r.name for r in client.app.state.core.refused] == ["beta"]  # type: ignore[attr-defined]
    assert client.get("/static/shared/x.js").text == "// alpha\n"
    (found,) = findings(client)
    assert found["subject"] == "beta" and "shared/x.js" in found["message"]


# ── translation keys: the same owners, never the host blamed ──


def locales(name: str, texts: dict[str, str], root: Path, *, order: int) -> Distribution:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "en.json").write_text(json.dumps(texts), encoding="utf-8")

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(ROUTERS_SLOT, name, _router(), order=500)
        contribute_assets(ctx, locales=directory, order=order)

    return Distribution(name, "0.7", register, needs=("openartifact",))


def test_a_foreign_key_of_the_host_with_a_smaller_order_refuses_the_foreign_one_and_the_app_starts(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(locales("notes", {"nav.board.label": MARK}, tmp_path, order=50))
    assert client.get("/").status_code == 200
    assert i18n.t("nav.board.label", "en") == "Board"  # the host's text
    assert client.get("/notes").status_code == 404
    assert [r.name for r in client.app.state.core.refused] == ["notes"]  # type: ignore[attr-defined]
    (found,) = findings(client)
    assert found["subject"] == "notes" and "translations" in found["message"]
    assert str(tmp_path) not in found["message"]


def test_the_name_of_a_language_stays_the_hosts_against_a_smaller_order(tmp_path: Path) -> None:
    """``_name`` is metadata: nobody is refused for it, the owner keeps it (here the host, not the smaller number)."""
    core = build_core([locales("notes", {"_name": MARK, "notes.only": "n"}, tmp_path, order=50)])
    install_assets(core, templates())
    assert i18n.language_name("en") == "English"
    assert i18n.t("notes.only", "en") == "n"


@pytest.mark.parametrize(("first", "second"), [(10, 2000), (2000, 10)])
def test_of_two_foreign_distributions_with_a_shared_key_the_later_in_the_load_order_is_refused(
    tmp_path: Path, first: int, second: int
) -> None:
    alpha = locales("alpha", {"shared.key": "alpha"}, tmp_path, order=first)
    zeta = locales("zeta", {"shared.key": "zeta"}, tmp_path, order=second)
    for found in itertools.permutations([alpha, zeta]):
        core = build_core(list(found), layout={LOCALES_SLOT: ["zeta"]})
        with pytest.raises(
            AssetsError, match=r"translations of zeta refused.*shared\.key \(alpha\)"
        ) as refused:
            install_assets(core, templates())
        assert refused.value.distribution == "zeta"


# ── the example keeps working ──


@pytest.fixture
def notes(monkeypatch: pytest.MonkeyPatch) -> Generator[Distribution, None, None]:
    """The example, imported from its source directory for this test only."""
    monkeypatch.syspath_prepend(str(EXAMPLE))
    sys.modules.pop("openartifact_notes_example", None)
    module = __import__("openartifact_notes_example")
    yield module.distribution
    sys.modules.pop("openartifact_notes_example", None)


def test_the_example_distribution_keeps_its_files_under_its_own_name_and_loads(
    notes: Distribution,
) -> None:
    core = build_core([notes])
    assert [d.name for d in core.loaded] == ["openartifact", notes.name]
    env = templates()
    install_assets(core, env)  # no conflict: every file of the example is under notes/
    assert core.refused == []
    assert env.env.loader is not None
    assert any(n.startswith("notes/") for n in env.env.loader.list_templates())
