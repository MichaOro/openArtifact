"""Translations, rendered pages and static files are byte-identical to what they were before the assets moved into slots of the
core (ADR-131, addendum 3). The golden file is ``tests/fixtures/assets_golden.json``; a deliberate change of a text, a
template or a static file is a change of that file in the same commit (``python3 -m tests.test_assets_golden`` writes it: the
test's own :func:`capture` on the client of the ``client`` fixture)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path

from fastapi.testclient import TestClient

from openartifact import i18n
from tests.golden_support import fixture_client, page_without_version
from tests.test_shell_golden import page_paths

GOLDEN = Path(__file__).parent / "fixtures" / "assets_golden.json"
STATIC = Path(__file__).parent.parent / "openartifact" / "static"
#: Static files that are sampled: stylesheets, scripts, an icon, plus paths that must stay missing.
SAMPLE = (
    "css/base.css",
    "js/main.js",
    "js/i18n.js",
    "js/tasks/main.js",
    "favicon.svg",
    "css/assistant.css",
    "js/../css/base.css",
    "nope.txt",
    "js",
    "../templates/base.html",
)
# the parts of a page that change from one run to the next: the ids of the rows the database made (the application's version is
# replaced by a placeholder, so a release changes no golden)
VOLATILE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def translations() -> dict[str, object]:
    out: dict[str, object] = {"languages": i18n.languages()}
    for code in i18n.languages():
        text = json.dumps(i18n.messages(code), sort_keys=True, ensure_ascii=False)
        out[code] = {
            "name": i18n.language_name(code),
            "keys": len(i18n.messages(code)),
            "sha256": digest(text.encode()),
        }
    return out


def pages(client: TestClient) -> dict[str, object]:
    out: dict[str, object] = {}
    for path in page_paths():
        response = client.get(path, follow_redirects=False)
        body = VOLATILE.sub("", page_without_version(response.text))
        out[path] = {
            "status": response.status_code,
            "content-type": response.headers.get("content-type", ""),
            "sha256": digest(body.encode()),
        }
    # the pages in German, too: the dictionary is part of the page
    for path in ("/", "/pipelines", "/settings/personal"):
        response = client.get(path, follow_redirects=False, headers={"Accept-Language": "de"})
        out[f"{path} [de]"] = {
            "status": response.status_code,
            "sha256": digest(VOLATILE.sub("", page_without_version(response.text)).encode()),
        }
    return out


def static_files(client: TestClient) -> dict[str, object]:
    out: dict[str, object] = {}
    for rel in SAMPLE:
        response = client.get(f"/static/{rel}", follow_redirects=False)
        out[rel] = {
            "status": response.status_code,
            "content-type": response.headers.get("content-type", ""),
            "cache-control": response.headers.get("cache-control", ""),
            "content-length": response.headers.get("content-length", ""),
            "sha256": digest(response.content) if response.status_code == 200 else "",
        }
    return out


def capture(client: TestClient) -> dict[str, dict[str, object]]:
    """What the golden file holds: the test compares it, ``python3 -m tests.test_assets_golden`` writes it."""
    return {"translations": translations(), "pages": pages(client), "static": static_files(client)}


def differing_entries(got: Mapping[str, object], golden: Mapping[str, object]) -> str:
    """The entries of one part that are not the golden's, by name: changed, new (not in the golden) and gone (only in it)."""
    groups = {
        "changed": sorted(key for key in got.keys() & golden.keys() if got[key] != golden[key]),
        "new": sorted(got.keys() - golden.keys()),
        "gone": sorted(golden.keys() - got.keys()),
    }
    return "; ".join(f"{name}: {', '.join(keys)}" for name, keys in groups.items() if keys)


def test_translations_pages_and_static_files_are_the_golden_ones(client: TestClient) -> None:
    golden = json.loads(GOLDEN.read_text())
    got = capture(client)
    for part in ("translations", "static", "pages"):
        assert got[part] == golden[part], (
            f"The part {part!r} is not what the golden holds ({differing_entries(got[part], golden[part])}). "
            "If a text, a template, a static file or a page was changed ON PURPOSE, write the golden anew in the same "
            "commit: python3 -m tests.test_assets_golden. If not, this change is unintended."
        )
    assert len(got["pages"]) >= 10


def test_the_golden_file_has_content_to_prove_something() -> None:
    golden = json.loads(GOLDEN.read_text())
    assert golden["translations"]["en"]["keys"] > 500
    statuses = {e["status"] for e in golden["static"].values()}
    assert 200 in statuses and 404 in statuses
    assert any(e["status"] == 200 for e in golden["pages"].values())


if __name__ == "__main__":
    with fixture_client() as writer_client:
        captured = capture(writer_client)
    GOLDEN.write_text(json.dumps(captured, indent=1, sort_keys=True) + "\n", encoding="utf-8")
