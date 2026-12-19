"""What the golden tests share so that a release does not change them: the application's version, written where the output carries it,
becomes a fixed placeholder before the output is hashed or compared. Only the places that ARE the version are replaced (the sidebar
footer, the OpenAPI ``info.version``, the ``version`` of the health answer), never an arbitrary equal substring elsewhere.
The build of the static files (``/static/<build>/js/main.js``) changes with every edit of a script or stylesheet; :func:`without_build`
takes it out, so a page is compared by the file it names, and ``tests/test_versioned_static.py`` pins that it names the build.
:func:`fixture_client` is the client of the ``client`` fixture for the commands that write a golden outside pytest."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact import version
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import alembic_config

#: What stands for the application's version in a golden file.
PLACEHOLDER = "<version>"
#: The names under which modules of the application hold the version (bound at import, so a patch must reach each).
_BOUND_NAMES = ("__version__", "APP_VERSION")


def _footer(value: str) -> str:
    return f'<span class="sidebar__footer-text">v{value}</span>'


_BUILD = re.compile(r"/static/v[0-9a-f]{12}/")


def without_build(text: str) -> str:
    """``text`` with the build taken out of every URL of a static file: ``/static/v0123456789ab/js/main.js`` is ``/static/js/main.js``."""
    return _BUILD.sub("/static/", text)


#: The hints that name the modules a page will load: they follow the import graph of the scripts, so a goldens that hashed them would change with every edit of a script.
_PRELOAD = re.compile(r"\s*<link rel=\"modulepreload\"[^>]*>")


def page_without_version(html: str) -> str:
    """The rendered page with the version in the sidebar footer replaced by the placeholder, the build out of the static URLs and the module hints left out."""
    return _PRELOAD.sub(
        "", without_build(html.replace(_footer(version.__version__), _footer(PLACEHOLDER)))
    )


def openapi_without_version(schema: dict[str, Any]) -> dict[str, Any]:
    """The OpenAPI document with ``info.version`` (which must be the application's version) replaced by the placeholder."""
    assert schema["info"]["version"] == version.__version__
    return {**schema, "info": {**schema["info"], "version": PLACEHOLDER}}


def health_without_version(body: dict[str, Any], content_length: str) -> tuple[dict[str, Any], str]:
    """The health answer's body with its ``version`` replaced by the placeholder, and the content length that body has then."""
    assert body["version"] == version.__version__
    length = int(content_length) - len(version.__version__) + len(PLACEHOLDER)
    return {**body, "version": PLACEHOLDER}, str(length)


#: The application's real version, read before any patch.
_REAL = version.__version__
#: Every version :func:`patch_version` has set.
_PATCHED: set[str] = set()


def _application_modules() -> list[Any]:
    return [
        module
        for name, module in list(sys.modules.items())
        if module is not None and (name == "openartifact" or name.startswith("openartifact."))
    ]


class _PutBack:
    """Undoing its attribute ``armed`` puts the real version back into every module of the application that holds a version
    :func:`patch_version` set. That reaches a module first imported while the patch was active: it bound the patched version at
    import, and the monkeypatch never recorded it (the application imports some modules only when it is built)."""

    def __init__(self) -> None:
        # on the instance: the monkeypatch records False and sets it back on undo
        super().__setattr__("armed", False)

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        if name == "armed" and not value:
            for module in _application_modules():
                for attribute in _BOUND_NAMES:
                    if getattr(module, attribute, None) in _PATCHED:
                        setattr(module, attribute, _REAL)


def patch_version(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Make the application report ``value`` as its version: every module of it that bound the version at import gets it, and a
    module imported while the patch is active binds it from ``openartifact.version``. When the monkeypatch is undone every module
    holds the real version again, also one imported while the patch was active."""
    current = version.__version__
    if value != _REAL:
        _PATCHED.add(value)
    # recorded before the modules, so it is undone after them: no undo of a module brings a patched version back
    monkeypatch.setattr(_PutBack(), "armed", True)
    for module in _application_modules():
        for attribute in _BOUND_NAMES:
            if getattr(module, attribute, None) == current:
                monkeypatch.setattr(module, attribute, value)


@contextmanager
def fixture_client() -> Iterator[TestClient]:
    """The client the ``client`` fixture of ``tests/conftest.py`` gives a test, built the same way without pytest, so that a command
    that writes a golden (``python3 -m tests.test_assets_golden``) captures what the test compares: the environment of the autouse
    fixtures (no ``OPENARTIFACT_*`` variable of the developer, no download from GitHub's API), the settings of the ``settings``
    fixture on a temporary directory, the environment alembic reads and a database migrated to head (``unmigrated_settings`` and
    ``migrated_settings``, which copy a template migrated the same way), and the application with its real lifespan. No network, no
    browser and no server are needed; the variables and the address set here are put back and the directory removed when the block
    ends."""
    from openartifact.agents import github_copy

    with pytest.MonkeyPatch.context() as patch, tempfile.TemporaryDirectory() as tmp:
        for name in [n for n in os.environ if n.upper().startswith("OPENARTIFACT_")]:
            patch.delenv(name)
        patch.setattr(github_copy, "API_BASE", "http://127.0.0.1:9")
        settings = Settings(  # type: ignore[call-arg]
            data_dir=Path(tmp),
            database_filename="test.db",
            code_nodes_enabled=True,
            code_nodes_without_token=True,
            code_runtime="unsandboxed",
            allowed_hosts="testserver",
            _env_file=None,
        )
        patch.setenv("OPENARTIFACT_DATA_DIR", str(settings.data_dir))
        patch.setenv("OPENARTIFACT_DATABASE_FILENAME", settings.database_filename)
        command.upgrade(alembic_config(), "head")
        with TestClient(_create_app(settings)) as client:
            yield client
