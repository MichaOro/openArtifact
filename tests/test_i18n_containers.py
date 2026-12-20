"""The dictionary is one cached script per language, not part of every page (ADR-190, ADR-188, ADR-192, ADR-056)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import i18n
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.i18n.containers import DICTIONARY_GLOBAL, dictionary_file
from openartifact.web.generated import GeneratedFiles
from tests.helpers import dictionary_messages

IMMUTABLE = "public, max-age=31536000, immutable"
BLOCK = re.compile(r'<script type="application/json" id="i18n">(.*?)</script>', re.S)
BUILD = re.compile(r"/static/(v[0-9a-f]{12})/")


def dictionary_url(client: TestClient, language: str = "en") -> str:
    found = BLOCK.search(client.get("/", cookies={"oa_lang": language}).text)
    assert found
    src: str = json.loads(found[1])["src"]
    return src


# ── the files ──


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_file_of_a_language_is_its_dictionary_and_nothing_else(
    client: TestClient, language: str
) -> None:
    url = dictionary_url(client, language)
    assert url.endswith(f"/i18n/{language}.js")
    got = client.get(url, headers={"accept-encoding": "identity"})
    assert got.status_code == 200
    assert got.headers["content-type"] == "text/javascript; charset=utf-8"  # a classic script
    assert dictionary_messages(got.text) == i18n.messages(
        language
    )  # the language over English, as the server's t() sees it
    assert got.content == dictionary_file(language)  # stable bytes for stable texts


def test_the_file_is_in_the_fast_index_gzipped_immutable_and_revalidates_on_its_etag(
    client: TestClient,
) -> None:
    url = dictionary_url(client)
    packed = client.get(url, headers={"accept-encoding": "gzip"})
    assert packed.headers["cache-control"] == IMMUTABLE
    assert packed.headers["content-encoding"] == "gzip"
    assert packed.headers["vary"] == "Accept-Encoding"
    assert dictionary_messages(packed.text) == i18n.messages("en")  # the client undoes the gzip
    again = client.get(
        url, headers={"accept-encoding": "gzip", "if-none-match": packed.headers["etag"]}
    )
    assert again.status_code == 304 and again.content == b""


def test_the_language_is_in_the_url_so_two_languages_never_share_a_cached_file(
    client: TestClient,
) -> None:
    english, german = dictionary_url(client, "en"), dictionary_url(client, "de")
    assert english != german
    assert dictionary_messages(client.get(english).text)["common.save"] == "Save"
    assert dictionary_messages(client.get(german).text)["common.save"] == "Speichern"


def test_a_page_no_longer_carries_the_texts_and_names_the_script_to_run_before_the_modules(
    client: TestClient,
) -> None:
    html = client.get("/").text
    assert (
        "common.save" not in html and "Add lane" in html
    )  # server-rendered text stays, the dictionary is gone
    block = BLOCK.search(html)
    assert block and len(block[1]) < 1200
    url = dictionary_url(client)
    script = html.index(f'<script defer fetchpriority="high" src="{url}"></script>')
    assert html.index('id="i18n"') < script < html.index("js/theme.js")
    # deferred classic scripts and module scripts run in document order: the dictionary is first, every module script is after it
    assert html.count('<script defer fetchpriority="high" src="') == 1 and script < html.index(
        '<script type="module"'
    )


# ── the build ──


def _app_build(
    settings: Settings, edit: Callable[[Mapping[str, dict[str, str]]], None] | None = None
) -> str:
    """The build a new application makes, with ``edit`` applied to the merged dictionaries before they are installed."""
    original = i18n.install

    def install(merged: Mapping[str, dict[str, str]]) -> None:
        copy = {code: dict(texts) for code, texts in merged.items()}
        if edit is not None:
            edit(copy)
        original(copy)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(i18n, "install", install)
        with TestClient(_create_app(settings)) as client:
            found = BUILD.search(client.get("/").text)
            assert found
            return found[1]


def test_changing_one_translation_changes_the_build_and_an_unchanged_tree_does_not(
    migrated_settings: Settings,
) -> None:
    before = _app_build(migrated_settings)
    assert _app_build(migrated_settings) == before  # the same tree, the same build

    def reword(merged: Any) -> None:
        merged["de"]["common.save"] += " jetzt"

    assert (
        _app_build(migrated_settings, reword) != before
    )  # a translation alone: a new URL for the file


def test_the_build_follows_the_generated_bytes_and_ignores_their_order() -> None:
    one, two = GeneratedFiles(), GeneratedFiles()
    one.add("i18n/en.js", b"{}")
    one.add("i18n/de.js", b"{}")
    two.add("i18n/de.js", b"{}")
    two.add("i18n/en.js", b"{}")
    other = GeneratedFiles()
    other.add("i18n/en.js", b"{}")
    other.add("i18n/de.js", b'{"a":"b"}')
    assert one.build("v0123456789ab") == two.build("v0123456789ab")
    assert one.build("v0123456789ab") != other.build("v0123456789ab")
    assert one.build("v0123456789ab") != one.build("v0123456789ac")
    assert re.fullmatch(r"v[0-9a-f]{12}", one.build("v0123456789ab"))
    assert GeneratedFiles().build("v0123456789ab") == "v0123456789ab"
    with pytest.raises(ValueError):
        one.add("i18n/en.js", b"")


# ── what the file may hold, and where the immutable class stops ──


def test_the_files_hold_dictionary_strings_only(client: TestClient) -> None:
    for language in i18n.languages():
        data = dictionary_messages(client.get(dictionary_url(client, language)).text)
        shipped = i18n.messages(language)
        assert data == shipped
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in data.items())


def test_nothing_outside_the_build_prefix_is_public_or_immutable(client: TestClient) -> None:
    for path in ("/", "/pipelines", "/settings/personal", "/api/health", "/static/js/i18n.js"):
        header = client.get(path).headers.get("cache-control", "")
        assert "immutable" not in header and "public" not in header, path
    # the dictionary of a build that is not the current one is not served as a file of the index
    stale = re.sub(r"/static/v[0-9a-f]{12}/", "/static/v000000000000/", dictionary_url(client))
    assert "immutable" not in client.get(stale).headers.get("cache-control", "")


def test_a_key_german_lacks_is_english_in_its_file(migrated_settings: Settings) -> None:
    """The fallback is made when the file is made: the browser never has to look in a second language."""
    original = i18n.install

    def install(merged: Mapping[str, dict[str, str]]) -> None:
        copy = {code: dict(texts) for code, texts in merged.items()}
        english = copy["en"]["credentials.copy"]
        del copy["de"]["credentials.copy"]
        assert english
        original(copy)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(i18n, "install", install)
        with TestClient(_create_app(migrated_settings)) as client:
            german = dictionary_messages(client.get(dictionary_url(client, "de")).text)
            assert german["credentials.copy"] == "Copy"
            assert german["common.save"] == "Speichern"


# ── what the script holds ──


def test_the_script_is_one_assignment_to_one_property_and_escapes_what_a_script_must() -> None:
    """The texts are a JSON text parsed by the script; backslash, the quote of the literal, the two line separators and ``<`` cannot end it or be misread."""
    nasty = (
        'a "quote" it\'s \\ back\\slash \\u003c \\n </script><!-- \u2028 \u2029 \n tab\t ü 😀 {x}'
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(i18n, "messages", lambda code: {"common.save": nasty})
        script = dictionary_file("en").decode()
    assert script.startswith(f"globalThis.{DICTIONARY_GLOBAL}=JSON.parse(")
    assert script.count("\n") == 1 and script.endswith(");\n")  # one statement, one line
    for raw in ("\u2028", "\u2029", "<", "</script"):
        assert raw not in script
    assert dictionary_messages(script)["common.save"] == nasty
