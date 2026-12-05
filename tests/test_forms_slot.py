"""The forms are a slot of distribution 0 (``openartifact.forms``, ADR-131 addendum 4): a distribution that needs it adds a
directory of manifests or manifest objects, they appear in the API of that application only, and a name that is taken or a contribution that cannot be read
raises a FormsError that names the distribution (fail closed, add. 15)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, FORMS_SLOT, FormsError, build_core, forms_of
from openartifact.ui import forms
from openartifact_core import Distribution, DistributionContext


def manifest(name: str, title: str = "Extra") -> dict[str, Any]:
    return {
        "schema": 1,
        "name": name,
        "sections": [
            {
                "key": "main",
                "title": title,
                "fields": [{"key": "note", "widget": "text", "label": "Note"}],
            }
        ],
    }


def extra_directory(root: Path, *names: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        (root / f"{name}.yaml").write_text(yaml.safe_dump(manifest(name)), encoding="utf-8")
    return root


def adding(*values: object, name: str = "notes") -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for i, value in enumerate(values):
            ctx.contribute(FORMS_SLOT, f"{name}-{i}", value, order=500 + i)

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def with_distributions(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Distribution]], None]:
    def announce(found: list[Distribution]) -> None:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)

    return announce


def app_client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(_create_app(settings)) as c:
        yield c


def test_distribution_0_contributes_the_shipped_directory() -> None:
    core = build_core()
    (only,) = core.contributions(FORMS_SLOT)
    assert (only.distribution, only.value) == ("openartifact", forms.FORMS_DIR)
    assert list(forms_of(core)) == list(forms.FORMS)


def test_a_directory_and_a_manifest_object_add_forms(tmp_path: Path) -> None:
    directory = extra_directory(tmp_path / "forms", "extra_a")
    obj = forms.FormManifest.model_validate(manifest("extra_b"))
    found = forms_of(build_core([adding(directory, obj)]))
    assert list(found) == [*forms.FORMS, "extra_a", "extra_b"]
    assert "extra_a" not in forms.FORMS  # the shipped mapping is never changed


def test_a_taken_name_raises_with_the_distribution_of_the_later_contribution(
    tmp_path: Path,
) -> None:
    """Owner decision (add. 15): a taken name used to be refused with a log line and the rest stayed."""
    shipped = extra_directory(tmp_path / "one", "extra_a", "guard")
    with pytest.raises(
        FormsError, match=r"form 'guard' of notes refused: the name is taken by openartifact"
    ) as caught:
        forms_of(build_core([adding(shipped)]))
    assert caught.value.distribution == "notes"
    first = extra_directory(tmp_path / "two", "extra_a")
    second = extra_directory(tmp_path / "three", "extra_a")
    with pytest.raises(
        FormsError, match=r"form 'extra_a' of notes refused: the name is taken by notes"
    ):
        forms_of(build_core([adding(first, second)]))


def test_an_unreadable_contribution_raises_with_the_distribution(tmp_path: Path) -> None:
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "broken.yaml").write_text("- not a mapping\n", encoding="utf-8")
    with pytest.raises(FormsError, match=r"forms of notes cannot be read \(FormError") as caught:
        forms_of(build_core([adding(bad)]))
    assert caught.value.distribution == "notes"
    with pytest.raises(FormsError, match="neither a directory nor a form manifest"):
        forms_of(build_core([adding(42)]))


def test_the_extra_form_is_in_the_api_of_its_app_only(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Distribution]], None],
    tmp_path: Path,
) -> None:
    directory = extra_directory(tmp_path / "forms", "extra_a")
    with_distributions([adding(directory), DISTRIBUTION])
    for c in app_client(migrated_settings):
        names = [f["name"] for f in c.get("/api/forms").json()]
        assert names == [*forms.FORMS, "extra_a"]
        one = c.get("/api/forms/extra_a")
        assert one.status_code == 200
        assert one.json()["sections"][0]["fields"][0]["key"] == "note"
        assert c.get("/api/ui-layouts/forms/extra_a").status_code == 200
    # a second app of the same process without the distribution: nothing leaked
    with_distributions([DISTRIBUTION])
    for c in app_client(migrated_settings):
        assert [f["name"] for f in c.get("/api/forms").json()] == list(forms.FORMS)
        assert c.get("/api/forms/extra_a").status_code == 404
        assert c.get("/api/ui-layouts/forms/extra_a").status_code == 404
    assert "extra_a" not in forms.FORMS
