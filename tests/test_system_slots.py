"""The sections of the system's window and the checks of the startup findings (ADR-131, addendum 25): distribution 0 alone gives the same
pages and no manifest; a distribution that needs it adds a section (on every page), and a check whose findings carry its name; a check
that raises or answers wrongly is isolated and reported, and the start goes on; the built-in sections and checks are locked."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Generator, Iterable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.startup_findings import CheckContext, Finding
from openartifact.ui.regions import system
from openartifact.ui.regions.shell import PAGE as SHELL_PAGE
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    page_modules,
)
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
SECTION = (
    '    <section class="system__section" data-system-section="extra" hidden>'
    "<h3 data-system-heading>Extra</h3></section>\n"
)


def section_distribution(
    tmp_path: Path, *, module: str = "/static/extra/system.js"
) -> Distribution:
    path = tmp_path / "templates" / "extra" / "system.html"
    path.parent.mkdir(parents=True)
    path.write_text(SECTION)

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=tmp_path / "templates")
        ctx.contribute(
            system.SECTIONS_SLOT,
            "extra",
            PageComponent("extra/system.html", module=module),
            order=300,
        )

    return Distribution("extra", "0.1", register, needs=("openartifact",))


def checking(name: str, check: Callable[[CheckContext], Iterable[Finding]]) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(system.FINDINGS_SLOT, f"look-{name}", check, order=1000)

    return Distribution(name, "0.1", register, needs=("openartifact",))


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


def rows(client: TestClient) -> list[dict[str, str]]:
    return client.get("/api/startup-findings").json()  # type: ignore[no-any-return]


# ── distribution 0 alone ─────────────────────────────────────────────────────────────────────────────────────


def test_the_built_in_sections_and_checks_are_in_hundreds_and_locked() -> None:
    core = build_core()
    sections = core.contributions(system.SECTIONS_SLOT)
    assert [(c.key, c.order, c.adapt) for c in sections] == [
        ("executions", 100, "locked"),
        ("findings", 200, "locked"),
    ]
    checks = core.contributions(system.FINDINGS_SLOT)
    assert [c.key for c in checks] == [
        "unknown-settings",
        "security",
        "runner-directory",
        "distributions-refused",
        "layout-hide",
    ]
    assert all(c.order % 100 == 0 and c.adapt == "locked" for c in checks)


def test_the_region_belongs_to_the_shell_page_and_has_no_manifest_alone(client: TestClient) -> None:
    core = build_core()
    assert system.SECTIONS_SLOT in region_slots(core, SHELL_PAGE)
    assert page_modules(core, SHELL_PAGE) == {}
    for path in ("/", "/pipelines", "/agents/x", "/executions"):
        assert 'id="page-modules"' not in client.get(path).text


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_sections_of_the_js_side_are_the_servers() -> None:
    script = (
        "import * as m from './components/system-model.js';"
        "console.log(JSON.stringify({slot: m.SECTIONS_SLOT, keys: m.SECTIONS}));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    server = [c.key for c in build_core().contributions(system.SECTIONS_SLOT)]
    assert json.loads(done.stdout) == {"slot": system.SECTIONS_SLOT, "keys": server}


def test_a_layout_cannot_hide_a_built_in_section_or_check() -> None:
    core = build_core(hide={system.SECTIONS_SLOT: ["findings"], system.FINDINGS_SLOT: ["security"]})
    assert [c.key for c in core.contributions(system.SECTIONS_SLOT)] == ["executions", "findings"]
    assert "security" in [c.key for c in core.contributions(system.FINDINGS_SLOT)]
    assert {(h.slot, h.key) for h in core.hide_refused} == {
        (system.SECTIONS_SLOT, "findings"),
        (system.FINDINGS_SLOT, "security"),
    }


# ── a section of another distribution ───────────────────────────────────────────────────────────────────────


def test_a_foreign_section_is_in_the_window_of_every_page_after_the_built_in_ones(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(section_distribution(tmp_path))
    for path in ("/", "/pipelines", "/executions", "/settings/personal"):
        page = client.get(path).text
        assert page.index('data-system-section="findings"') < page.index(
            'data-system-section="extra"'
        ), path
        assert page.index('data-system-section="extra"') < page.index(
            "</dialog>", page.index("system-modal")
        )
        manifest = json.loads(without_build(BLOCK.search(page).group(1)))  # type: ignore[union-attr]
        entry = manifest["slots"][system.SECTIONS_SLOT]
        assert [e["module"] for e in entry["entries"]] == ["/static/extra/system.js"]
        assert entry["order"] == ["executions", "findings", "extra"]


def test_a_foreign_section_without_a_module_is_drawn_and_needs_no_manifest(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    page = start(section_distribution(tmp_path, module="")).get("/").text
    assert 'data-system-section="extra"' in page
    assert 'id="page-modules"' not in page


# ── the checks of the startup findings ──────────────────────────────────────────────────────────────────────


def test_the_findings_of_a_foreign_check_carry_its_distribution(
    start: Callable[..., TestClient],
) -> None:
    def check(context: CheckContext) -> Iterable[Finding]:
        assert context.registry is not None and context.settings is not None
        return [Finding("odd", "notice", "the thing", "Something is odd.")]

    client = start(checking("extra", check))
    found = [r for r in rows(client) if r["code"].startswith("extra:")]
    assert [(r["code"], r["severity"], r["subject"]) for r in found] == [
        ("extra:odd", "notice", "the thing")
    ]
    assert found[0]["message"] == "The distribution extra reports: Something is odd."


def test_a_check_cannot_pose_as_distribution_0_or_another_distribution() -> None:
    from openartifact.startup_findings import foreign_findings

    context = CheckContext(Settings(), (), None)
    made = foreign_findings(
        "extra",
        "look",
        lambda _: [
            Finding("security_warning", "warning", "", "Weak."),
            Finding("extra:x", "notice", "", "Y."),
        ],
        context,
    )
    assert [f.code for f in made] == ["extra:security_warning", "extra:x"]
    assert all(f.distribution == "extra" for f in made)
    assert Finding("security_warning", "warning", "", "Weak.").distribution == ""


def test_a_check_that_raises_is_isolated_reported_and_the_start_goes_on(
    start: Callable[..., TestClient],
) -> None:
    def broken(context: CheckContext) -> Iterable[Finding]:
        raise RuntimeError("no way\nsecond line")

    def fine(context: CheckContext) -> Iterable[Finding]:
        return [Finding("note", "notice", "", "Fine.")]

    client = start(checking("broken", broken), checking("fine", fine))
    assert client.get("/").status_code == 200
    by_code = {r["code"]: r for r in rows(client)}
    failed = by_code["broken:check_failed"]
    assert failed["severity"] == "warning"
    assert "check look-broken of the distribution broken" in failed["message"]
    assert "RuntimeError: no way" in failed["message"] and "second line" not in failed["message"]
    assert "fine:note" in by_code  # the other distribution's check ran


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(lambda c: 5, id="not-iterable"),
        pytest.param(lambda c: ["text"], id="not-a-finding"),
        pytest.param(lambda c: [Finding("x", "loud", "", "m")], id="unknown-severity"),  # type: ignore[arg-type]
    ],
)
def test_a_check_that_answers_wrongly_is_reported_as_failed(
    start: Callable[..., TestClient], answer: Callable[[CheckContext], Iterable[Finding]]
) -> None:
    client = start(checking("wrong", answer))
    assert "wrong:check_failed" in {r["code"] for r in rows(client)}


def test_one_check_makes_at_most_fifty_findings() -> None:
    from openartifact.startup_findings import MAX_PER_CHECK, foreign_findings

    many = lambda _: [Finding(f"c{i}", "notice", "", f"m{i}") for i in range(80)]  # noqa: E731
    made = foreign_findings("extra", "look", many, CheckContext(Settings(), (), None))
    assert len(made) == MAX_PER_CHECK


def test_without_a_foreign_check_the_findings_are_the_same_as_before(tmp_path: Path) -> None:
    """The built-in checks give what ``collect`` always gave, in the order it gave it."""
    from openartifact.startup_findings import collect

    settings = Settings(data_dir=tmp_path)
    names = {"OPENARTIFACT_API_TOCKEN": "x"}
    with_core = collect(settings, environ=names, env_file=None, registry=build_core())
    without = collect(settings, environ=names, env_file=None)
    assert with_core == without
    assert with_core[0].code == "unknown_setting"
