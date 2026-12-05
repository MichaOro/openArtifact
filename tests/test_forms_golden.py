"""The forms API and the personal settings are identical to what they were before the forms became a slot of distribution 0
(ADR-131, addendum 4): the list and every form, in English and German, as a hash of the canonical JSON (a readable diff is
``/api/forms`` itself), and the defaults of the personal settings in full. ``tests/fixtures/forms_golden.json`` changes only with
a deliberate change of a manifest or a locale text, in the same commit."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact import personal_settings

GOLDEN = Path(__file__).parent / "fixtures" / "forms_golden.json"
LANGUAGES = ("en", "de")


def _hash(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def observed(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = {"list": {}, "forms": {}}
    for language in LANGUAGES:
        headers = {"Accept-Language": language}
        listed = client.get("/api/forms", headers=headers).json()
        out["list"][language] = {"names": [f["name"] for f in listed], "hash": _hash(listed)}
        for form in listed:
            one = client.get(f"/api/forms/{form['name']}", headers=headers)
            assert one.status_code == 200
            assert one.json() == form
            out["forms"][f"{language}/{form['name']}"] = _hash(one.json())
    out["personal_defaults"] = personal_settings.defaults()
    return out


def test_the_forms_api_and_the_personal_defaults_are_as_they_were(client: TestClient) -> None:
    seen = observed(client)
    assert seen == json.loads(GOLDEN.read_text(encoding="utf-8"))
