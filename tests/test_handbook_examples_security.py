"""Chapter 21 of the handbook, credentials and security: the example of the page that masks a secret runs, and every fact the pages state
(the types and their fields, the messages, the defaults, the limits of the sandbox, what is recorded) is checked against the code."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import quote, quote_plus

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact import maintenance
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.credentials import crypto
from openartifact.credentials.refs import MASK, forms_of, mask_text
from openartifact.credentials.types import EXTERNAL, INTERNAL, of_category
from openartifact.exceptions import ConfigurationError
from openartifact.runtime.policy import OperatorLimits, PolicyError, policy_for
from openartifact.runtime.protocol import JobLimits
from openartifact.runtime.runner import RunnerSettings, container_definition
from tests.handbook_examples import Example, check_page, examples, parse_blocks
from tests.handbook_pipeline_example import Spec, build_action, run_action, step_of
from tests.helpers import connect, graph_url, kind_of, node, post

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
PAGES = {
    "security": 2100,
    "security-credentials": 2110,
    "security-credential-types": 2120,
    "security-secret-references": 2130,
    "security-storage": 2140,
    "security-access": 2150,
    "security-running": 2160,
    "security-mistakes": 2170,
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
TOKEN = "security-chapter-token-" + "x" * 20
KEY = "0123456789abcdef" * 3
ECHO_KEY = "echo-key-0123456789"


def _page(name: str) -> Path:
    return HANDBOOK / f"{name}.md"


def _message(page: str, name: str) -> str:
    """The text of the block ``message=NAME`` of a page."""
    blocks = parse_blocks(TEXTS[page])
    found = [b for b in blocks if b.attrs.get("message") == name]
    assert len(found) == 1, name
    return found[0].text.strip()


@contextmanager
def _app(settings: Settings, **update: Any) -> Iterator[TestClient]:
    changed = settings.model_copy(update=update)
    with TestClient(_create_app(changed)) as client:
        yield client


@pytest.fixture
def secured(migrated_settings: Settings) -> Iterator[TestClient]:
    """An instance with an access token and a secret key; a client that sends the token. The loopback is allowed for the calls of nodes."""
    with _app(
        migrated_settings,
        api_token=TOKEN,
        secret_key=KEY,
        http_allow_private_networks=True,
    ) as client:
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        yield client


# ── the pages as a set ───────────────────────────────────────────────


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_of_every_page_follows_the_contract(page: str) -> None:
    meta = check_page(_page(page))
    assert (meta["id"], meta["order"], meta["since"]) == (page, PAGES[page], "0.1.0")


def test_the_chapter_page_lists_every_page_and_the_index_and_the_task_index_name_it() -> None:
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    assert "## 21 Credentials and security" in index
    for page in PAGES:
        assert f"({page}.md)" in index, page
        if page != "security":
            assert f"({page}.md)" in TEXTS["security"], page
    assert "(security.md)" in (HANDBOOK / "task-index.md").read_text(encoding="utf-8")
    assert index.index("## 18 ") < index.index("## 21 ") < index.index("## 23 ")


def test_the_page_of_the_example_has_only_the_pipeline_example_it_runs() -> None:
    assert set(examples(_page("security-secret-references"))) == {"secret-echo"}


# ── a secret in a header comes back as asterisks, and a replaced value is used by the next run ──


class _Echo(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        header = self.headers.get("Authorization", "")
        _Echo.seen.append(header)
        raw = json.dumps({"authorization": header}, separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def echo() -> Iterator[str]:
    _Echo.seen = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Echo)
    threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _store(client: TestClient, name: str, value: str, type_: str = "generic_api_key") -> Any:
    return client.post(
        "/api/credentials/external",
        json={"type": type_, "name": name, "fields": {"value": value}},
    )


def _echo_example(local: str) -> Example:
    example = examples(_page("security-secret-references"))["secret-echo"]
    for key, text in list(example._settings.items()):
        example._settings[key] = text.replace("https://echo.example.org", local)
    return example


CALL: Spec = {"Call": ("http", {})}


def test_the_example_of_the_page_shows_the_secret_as_asterisks(
    secured: TestClient, echo: str
) -> None:
    assert _store(secured, "ECHO_KEY", ECHO_KEY).status_code == 201
    example = _echo_example(echo)
    action = build_action(secured, example, CALL, "Echo")
    run = run_action(secured, action)
    (kind, block), *rest = example.observed
    assert (kind, block.attrs["step"], rest) == ("expected", "Call", [])
    assert step_of(run, "Call")["output"] == block.text.rstrip() == '{"authorization":"Bearer ***"}'
    assert _Echo.seen == [f"Bearer {ECHO_KEY}"]  # the service did receive the value
    assert ECHO_KEY not in json.dumps(run)  # and no trace of the run holds it


def test_a_replaced_value_is_used_by_the_next_node_that_starts(
    secured: TestClient, echo: str
) -> None:
    assert _store(secured, "ECHO_KEY", ECHO_KEY).status_code == 201
    action = build_action(secured, _echo_example(echo), CALL, "Echo")
    run_action(secured, action)
    changed = secured.patch(
        "/api/credentials/ECHO_KEY", json={"fields": {"value": "second-0123456"}}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["external"]["last_test_ok"] is None
    run_action(secured, action)
    assert _Echo.seen == [f"Bearer {ECHO_KEY}", "Bearer second-0123456"]
    assert "second-0123456" not in secured.get("/api/credentials").text
    assert (
        "A node that **starts** afterwards" not in TEXTS["security-credentials"]
    )  # the page says it in its own words
    assert "**starts**" in TEXTS["security-credentials"]


def test_a_disabled_and_a_deleted_credential_fail_the_node_with_the_messages_of_the_page(
    secured: TestClient, echo: str
) -> None:
    assert _store(secured, "ECHO_KEY", ECHO_KEY).status_code == 201
    action = build_action(secured, _echo_example(echo), CALL, "Echo")
    off = secured.put("/api/credentials/ECHO_KEY/enabled", json={"enabled": False})
    assert off.json()["status"] == "disabled"
    run = run_action(secured, action, status="failed")
    assert step_of(run, "Call")["reason"] == "Secret ECHO_KEY is switched off"
    assert step_of(run, "Call")["error_kind"] == "credentials_missing"
    assert secured.delete("/api/credentials/ECHO_KEY").status_code == 204
    run = run_action(secured, action, status="failed")
    assert step_of(run, "Call")["reason"] == "Secret ECHO_KEY does not exist"
    for text in ("Secret NAME is switched off", "Secret NAME does not exist"):
        assert text.replace("NAME", "") and text.split("NAME")[0] in TEXTS["security-credentials"]
    assert _Echo.seen == []  # nothing was sent


def test_the_forms_of_a_value_that_the_page_lists_are_masked() -> None:
    value = "p@ss word"
    forms = forms_of(value)
    expected = {
        value: "As it is",
        quote(value, safe=""): "Percent-encoded",
        quote_plus(value): "Form-encoded",
        "cEBzcyB3b3Jk": "Base64",
    }
    for form, label in expected.items():
        assert form in forms, label
        assert f"`{form}`" in TEXTS["security-secret-references"], label
        assert mask_text(f"x {form} y", [value]) == f"x {MASK} y"
    assert MASK == "***"
    # what masking cannot find: a changed value
    assert mask_text(value[::-1], [value]) == value[::-1]


# ── what the page about the credentials says ─────────────────────────


def test_an_open_instance_refuses_to_store_and_to_make_a_token(client: TestClient) -> None:
    refused = _store(client, "KEY_ONE", "value-1")
    assert refused.status_code == 409
    assert (
        refused.json()["detail"] == "Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first"
    )
    made = client.post("/api/credentials/internal", json={"type": "api_access_token", "name": "ci"})
    assert made.status_code == 409
    assert (
        made.json()["detail"]
        == "Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token"
    )
    for page, text in (
        ("security-credentials", "Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first"),
        (
            "security-access",
            "Set OPENARTIFACT_API_TOKEN first: without it nothing asks for a token",
        ),
        ("security-storage", "Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first"),
    ):
        assert f"`{text}`" in TEXTS[page]


def test_a_credential_is_stored_listed_without_its_value_replaced_and_deleted(
    secured: TestClient,
) -> None:
    made = _store(secured, "GITHUB_TOKEN", "ghp_" + "A1" * 18, "github_pat")
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["type"], body["status"], body["external"]["last_test_ok"]) == (
        "github_pat",
        "active",
        None,
    )
    assert "ghp_" not in secured.get("/api/credentials").text
    assert secured.get("/api/credentials/GITHUB_TOKEN/uses").json() == []
    # a unique name, ignoring case
    again = _store(secured, "github_token", "value-1234", "generic_api_key")
    assert again.status_code == 422  # lower case is no name
    same = _store(secured, "GITHUB_TOKEN", "value-1234", "generic_api_key")
    assert same.status_code == 409
    assert same.json()["detail"] == 'A credential named "GITHUB_TOKEN" exists already'
    # the edit window sends an empty value: the stored value stays
    kept = secured.patch(
        "/api/credentials/GITHUB_TOKEN", json={"description": "d", "fields": {"value": ""}}
    )
    assert kept.status_code == 200 and kept.json()["description"] == "d"
    store = secured.app.state.secret_store  # type: ignore[attr-defined]
    import asyncio

    assert asyncio.run(_resolve(store, "GITHUB_TOKEN")).startswith("ghp_")
    assert secured.delete("/api/credentials/GITHUB_TOKEN").status_code == 204
    gone = secured.get("/api/credentials/GITHUB_TOKEN")
    assert gone.status_code == 404
    events = [e["action"] for e in secured.get("/api/security-events?limit=50").json()]
    assert "credential.deleted" in events


async def _resolve(store: Any, name: str) -> str:
    values: dict[str, str] = await store.resolve([name])
    return values[name]


def test_the_messages_of_the_credentials_page_are_the_ones_the_api_gives(
    secured: TestClient,
) -> None:
    def detail(response: Any, status: int) -> str:
        assert response.status_code == status, response.text
        text: str = response.json()["detail"]
        return text

    checks = [
        (
            _store(secured, "my-key", "v"),
            422,
            "A name has capitals, digits and underscores and starts with a letter (it is what ${secret:NAME} says)",
        ),
        (_store(secured, "A_KEY", "", "bearer_token"), 422, "Field value: a value is needed"),
        (
            _store(secured, "DB", "mysql://x", "postgres_connection"),
            422,
            "Field value: a connection URL starts with postgresql://",
        ),
        (
            _store(secured, "BIG", "x" * (8 * 1024 + 1)),
            422,
            "The value is longer than 8 KiB",
        ),
        (
            secured.post(
                "/api/credentials/external",
                json={
                    "type": "github_pat",
                    "name": "GH",
                    "fields": {"value": "v1234567", "base_url": "ftp://x"},
                },
            ),
            422,
            "Field base_url: an address starts with http:// or https://",
        ),
        (
            secured.post(
                "/api/credentials/external",
                json={
                    "type": "github_pat",
                    "name": "GH",
                    "fields": {"value": "v1234567", "base_url": "https://user:pw@host/api"},
                },
            ),
            422,
            "Field base_url: an address has no user name or password",
        ),
        (
            secured.post(
                "/api/credentials/external",
                json={"type": "github_pat", "name": "GH", "fields": {"value": "v", "x": "y"}},
            ),
            422,
            "Field x: not a field of GitHub access token",
        ),
    ]
    for response, status, text in checks:
        assert detail(response, status) == text
        assert text in "\n".join(TEXTS.values()).replace("`", ""), text
    assert _store(secured, "BEARER", "token-value-1", "bearer_token").status_code == 201
    no_test = secured.post("/api/credentials/BEARER/test")
    assert detail(no_test, 422) == "There is no connection test for Bearer token"
    secured.put("/api/credentials/BEARER/enabled", json={"enabled": False})
    github = _store(secured, "GH", "ghp_" + "B2" * 18, "github_pat")
    assert github.status_code == 201
    secured.put("/api/credentials/GH/enabled", json={"enabled": False})
    assert (
        detail(secured.post("/api/credentials/GH/test"), 409)
        == "Switch the credential on to test it"
    )
    assert "There is no connection test for Bearer token" in TEXTS["security-credential-types"]
    assert "Switch the credential on to test it" in TEXTS["security-credentials"]
    assert "The value must not be empty or contain NUL characters" in TEXTS["security-credentials"]


def test_a_changed_address_needs_the_value_again(secured: TestClient) -> None:
    assert _store(secured, "GH", "ghp_" + "C3" * 18, "github_pat").status_code == 201
    moved = secured.patch(
        "/api/credentials/GH", json={"fields": {"base_url": "https://ghe.example/api/v3"}}
    )
    assert moved.status_code == 422
    assert moved.json()["detail"] == (
        "Field base_url: a changed address needs the value again (it is not sent to an address it was not given for)"
    )
    assert f"`{moved.json()['detail']}`" in TEXTS["security-credentials"]
    done = secured.patch(
        "/api/credentials/GH",
        json={"fields": {"base_url": "https://ghe.example/api/v3", "value": "ghp_" + "D4" * 18}},
    )
    assert done.status_code == 200
    assert done.json()["external"]["settings"] == {"base_url": "https://ghe.example/api/v3"}


def test_the_names_and_limits_of_the_credentials_page_are_those_of_the_code() -> None:
    from openartifact.credentials.refs import NAME_PATTERN
    from openartifact.credentials.schemas import ExternalCreate
    from openartifact.credentials.store import MAX_VALUE_BYTES

    assert NAME_PATTERN == "[A-Z][A-Z0-9_]{0,63}"  # a letter and up to 63 more: 64 in all
    assert MAX_VALUE_BYTES == 8 * 1024
    fields = ExternalCreate.model_fields
    assert fields["description"].metadata[0].max_length == 500
    page = TEXTS["security-credentials"]
    for text in ("up to 64 characters", "up to 500 characters", "at most 8 KiB"):
        assert text in page


def test_the_columns_and_the_menu_of_the_page_are_those_of_the_template_and_the_script() -> None:
    template = (ROOT / "openartifact/templates/regions/credentials/credentials.html").read_text(
        encoding="utf-8"
    )
    script = (ROOT / "openartifact/static/js/credentials/credentials-page.js").read_text(
        encoding="utf-8"
    )
    en = json.loads((ROOT / "openartifact/i18n/locales/en.json").read_text(encoding="utf-8"))
    text = TEXTS["security-credentials"]
    assert en["common.internal"] == "Internal" and en["common.external"] == "External"
    assert en["credentials.new_credential"] == "New credential"
    assert 'data-tab="internal"' in template and 'data-tab="external"' in template
    for key in (
        "common.name",
        "common.type",
        "common.status",
        "credentials.last_test",
        "common.used_by",
    ):
        assert f"**{en[key]}**" in text, key
    for key in (
        "credentials.credentials_page.passed",
        "credentials.credentials_page.not_tested",
        "credentials.credentials_page.no_test_type",
        "common.active",
        "credentials.credentials_page.disabled",
        "credentials.credentials_page.store",
        "credentials.credentials_page.leave_empty_keep_stored_value",
        "credentials.page.nobody_refers",
        "credentials.page.nothing",
    ):
        assert en[key].rstrip(".") in text, key
    assert "**Failed**" in text and en["common.failed"] == "Failed"
    assert en["providers.test_connection"] == "Test connection"
    for key in (
        "credentials.credentials_page.delete",
        "credentials.credentials_page.disable",
        "credentials.credentials_page.enable",
        "common.edit",
    ):
        assert en[key].rstrip("…") in text.replace("...", ""), key
    assert en["credentials.credentials_page.delete_subject_with_its_stored"].startswith(
        "Delete {subject}"
    )
    assert en["credentials.page.still_referred"].split("{list}")[0] == "Still referred to by: "
    assert (
        "They will fail until the credential exists again." in en["credentials.page.still_referred"]
    )
    assert "Still referred to by: ... They will fail until the credential exists again." in text
    for entry in (
        "editor.setting_controls.no_credential",
        "editor.setting_controls.create_credential",
        "editor.setting_controls.edit_credential",
    ):
        assert f"**{en[entry]}**" in text, entry
    assert "Delete..." in text and "providers.test_connection" in script


# ── the types ────────────────────────────────────────────────────────

_CONSUMERS = {
    "github_pat": ["GitHub node", "GitHub MCP", "MCP Client", "coding agent"],
    "tavily_api_key": ["Tavily Search"],
    "openrouter_api_key": ["OpenRouter provider"],
    "openai_compatible_api_key": ["provider"],
    "postgres_connection": ["Postgres node", "Postgres Tool"],
    "bearer_token": ["HTTP request", "MCP Client"],
    "mcp_auth": ["MCP Client"],
    "generic_api_key": [
        "HTTP request",
        "Execute Command",
        "GitHub",
        "Postgres",
        "MCP Client",
        "provider",
    ],
    "keenable": ["Keenable Search"],
}
_ROW = re.compile(
    r"^\| \*\*(?P<label>[^*]+)\*\* \(`(?P<id>\w+)`\) \| (?P<fields>.+?) \| (?P<test>yes|no) \| (?P<used>.+?) \|$"
)


def test_the_table_of_the_types_is_the_registry() -> None:
    rows = {}
    for line in TEXTS["security-credential-types"].splitlines():
        found = _ROW.match(line)
        if found:
            rows[found["id"]] = found
    external = of_category(EXTERNAL)
    assert set(rows) == {t.id for t in external} == set(_CONSUMERS)
    assert len(external) == 9 and "Nine external types exist" in TEXTS["security-credential-types"]
    for kind in external:
        row = rows[kind.id]
        assert row["label"] == kind.label, kind.id
        assert (row["test"] == "yes") == kind.testable, kind.id
        assert row["fields"].count("(secret") == 1
        for field in kind.fields:
            assert f"**{field.label}**" in row["fields"], (kind.id, field.name)
            if not field.required and not field.secret:
                assert "optional" in row["fields"].split(f"**{field.label}**")[1].split(";")[0], (
                    kind.id
                )
        for word in _CONSUMERS[kind.id]:
            assert word in row["used"], (kind.id, word)
        assert set(kind.consumers), kind.id
    assert [t.id for t in of_category(INTERNAL)] == ["api_access_token", "mcp_access_token"]


def test_the_form_of_the_credential_window_has_the_fields_and_the_expiry_choices_of_the_page() -> (
    None
):
    form = yaml.safe_load(
        (ROOT / "openartifact/ui/forms/credential.yaml").read_text(encoding="utf-8")
    )
    fields = {f["key"]: f for s in form["sections"] for f in s["fields"]}
    expires = fields["expires"]
    assert [o["label"] for o in expires["options"]] == [
        "Never",
        "In 1 day",
        "In 30 days",
        "In 90 days",
        "In 1 year",
    ]
    for label in [o["label"] for o in expires["options"]]:
        assert f"**{label}**" in TEXTS["security-access"], label
    for kind in of_category(EXTERNAL):
        for field in kind.fields:
            assert fields[f"{kind.id}.{field.name}"]["label"] == field.label
    assert fields["name"]["config"]["max_length"] == 64
    assert fields["description"]["config"]["max_length"] == 500


def _settings(kind: str) -> dict[str, dict[str, Any]]:
    shared = yaml.safe_load(
        (ROOT / "openartifact/graph/nodes/_shared.yaml").read_text(encoding="utf-8")
    )["settings"]
    manifest = yaml.safe_load(
        (ROOT / f"openartifact/graph/nodes/{kind}.yaml").read_text(encoding="utf-8")
    )
    found: dict[str, dict[str, Any]] = {}
    for item in manifest["settings"]:
        if "use" in item:
            found[item["use"]] = {
                **shared[item["use"]],
                **{k: v for k, v in item.items() if k != "use"},
            }
        else:
            found[item["key"]] = item
    return found


def test_the_ways_a_node_chooses_a_credential_are_those_of_the_manifests() -> None:
    page = TEXTS["security-credential-types"]
    fields = [
        ("github", "secret", "Credential", ["github_pat"]),
        ("github_tool", "secret", "Credential", ["github_pat"]),
        ("agent", "git_secret", "Git credential", ["github_pat"]),
        ("tavily_tool", "secret", "Credential", ["tavily_api_key"]),
        ("keenable_search", "secret", "Credential", ["keenable"]),
    ]
    for kind, key, label, types in fields:
        setting = _settings(kind)[key]
        assert (setting["type"], setting["label"], setting["credential_types"]) == (
            "credential",
            label,
            types,
        )
    for word in ("**Credential**", "**Git credential**"):
        assert word in page
    names = [
        ("postgres", "secret", "Connection secret"),
        ("postgres_tool", "secret", "Connection secret"),
        ("mcp_tool", "secret", "Token secret"),
        ("agent", "ext_secret", "Model key secret"),
    ]
    for kind, key, label in names:
        setting = _settings(kind)[key]
        assert (setting["type"], setting["label"]) == ("text", label)
        assert f"**{label}**" in page
    for kind in ("code", "code_tool"):
        assert (
            _settings(kind)["secrets"]["label"] == "Secrets"
            and _settings(kind)["secrets"]["type"] == "lines"
        )
    assert "secrets" not in _settings("script")
    assert "The Code node" in page and "takes no secrets at all" in page
    assert "Secret with the API key" in page


# ── where a reference works, what is refused, what is plain text ─────


def _refuse(client: TestClient, kind: str, key: str, text: str) -> str:
    action = post(client, "/api/actions", name=f"Refuse {kind} {key}")
    response = client.post(
        f"{graph_url(action)}/nodes", json={"kind": kind, "name": "N", "config": {key: text}}
    )
    assert response.status_code == 422, (kind, key, response.text)
    detail = response.json()["detail"]
    assert isinstance(detail, str), detail
    return detail


def test_the_refusals_of_a_reference_in_the_wrong_place_are_the_ones_of_the_page(
    secured: TestClient,
) -> None:
    page = TEXTS["security-secret-references"]
    cases = [
        (
            "http",
            "url",
            "${secret:HOST}/items",
            "A secret reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address",
        ),
        (
            "postgres",
            "values",
            "${secret:TOKEN}",
            "${secret:NAME} cannot be used in this setting: a secret is not a value of the run",
        ),
        (
            "github",
            "repository",
            "${secret:TOKEN}",
            "${secret:NAME} cannot be used in this setting: a secret is not a value of the run",
        ),
        (
            "split_list",
            "source",
            "${secret:TOKEN}",
            "${secret:NAME} cannot be used here: the list is data that later nodes and the history show",
        ),
        (
            "set",
            "fields",
            "a = ${secret:TOKEN}",
            "${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show",
        ),
        (
            "http",
            "headers",
            "X: ${secret:lower}",
            "A secret reference must look like ${secret:NAME} with NAME in capitals, digits and underscores, starting with a letter",
        ),
    ]
    for kind, key, text, message in cases:
        assert _refuse(secured, kind, key, text) == message.replace(
            "${secret:NAME}", "${secret:NAME}"
        ), (kind, key)
        assert f"`{message}`" in page, message
    # the condition message, in the node that holds conditions
    action = post(secured, "/api/actions", name="Conditions")
    conditions = {
        "type": "group",
        "mode": "all",
        "items": [
            {
                "type": "condition",
                "value_type": "string",
                "operator": "equals",
                "left": "${secret:TOKEN}",
                "right": "x",
            }
        ],
    }
    refused = secured.post(
        f"{graph_url(action)}/nodes",
        json={"kind": "if", "name": "If", "config": {"conditions": conditions}},
    )
    assert refused.status_code == 422, refused.text
    message = "${secret:NAME} cannot be used in a condition: a branch could reveal the secret"
    assert refused.json()["detail"] == f"'Conditions': items[0]: {message}"
    assert f"`{message}`" in page and "`'Conditions': items[0]:`" in page


def test_a_reference_is_accepted_in_the_path_the_query_the_headers_and_the_body(
    secured: TestClient,
) -> None:
    action = post(secured, "/api/actions", name="Where")
    config = {
        "url": "https://api.example.org/items/${secret:PATH_KEY}?key=${secret:QUERY_KEY}",
        "headers": "Authorization: Bearer ${secret:HEADER_KEY}",
        "body": '{"k": "${secret:BODY_KEY}"}',
    }
    made = secured.post(
        f"{graph_url(action)}/nodes", json={"kind": "http", "name": "Call", "config": config}
    )
    assert made.status_code in (200, 201), made.text
    from openartifact.credentials.refs import substitute

    assert (
        substitute("/a/${secret:K}?q=${secret:K}", {"K": "a b/c"}, percent_encode=True)
        == "/a/a%20b%2Fc?q=a%20b%2Fc"
    )
    assert substitute("Bearer ${secret:K}", {"K": "a b"}) == "Bearer a b"
    assert substitute("${secret:K}", {"K": "${secret:K}"}) == "${secret:K}"


def test_a_token_shape_is_refused_when_saved_and_a_stored_value_when_published(
    secured: TestClient,
) -> None:
    action = post(secured, "/api/actions", name="Plain")
    trigger, output = kind_of(secured, action, "trigger"), kind_of(secured, action, "output")
    for edge in secured.get(graph_url(action)).json()["edges"]:
        secured.delete(f"{graph_url(action)}/edges/{edge['id']}")
    item = node(secured, action, "http", name="Call", config={"url": "https://api.example.org/"})
    connect(secured, action, trigger, "out", item, "in")
    connect(secured, action, item, "pass", output, "pass")
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
    refused = secured.patch(
        f"{graph_url(action)}/nodes/{item['id']}", json={"config": {"headers": f"X-Key: {token}"}}
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == _message("security-secret-references", "plain-save")
    assert token not in refused.text
    assert _store(secured, "SHOP_KEY", "shop-key-0123456789").status_code == 201
    saved = secured.patch(
        f"{graph_url(action)}/nodes/{item['id']}",
        json={"config": {"headers": "X-Key: shop-key-0123456789"}},
    )
    assert saved.status_code == 200, (
        saved.text
    )  # a stored value is no shape: the publish check finds it
    for body in (None, {"acknowledge": True}):
        publish = secured.post(f"{graph_url(action)}/publish", json=body)
        assert publish.status_code == 409, publish.text
        answer = publish.json()
        assert answer["code"] == "secret_in_plaintext"
        assert answer["detail"] == _message("security-secret-references", "plain-publish")
        assert [f["message"] for f in answer["findings"]] == [
            "the field 'headers' contains the value of the credential 'SHOP_KEY': use a reference (${secret:SHOP_KEY}) instead"
        ]
    page = TEXTS["security-secret-references"]
    assert (
        "`the field 'headers' contains the value of the credential 'SHOP_KEY': use a reference (${secret:SHOP_KEY}) instead`"
        in page
    )
    assert "`secret_in_plaintext`" in page


def test_the_shapes_and_the_warnings_of_the_page_are_the_ones_the_scan_knows() -> None:
    from openartifact.graph.secret_scan import assigned, shapes

    samples = {
        "a GitHub token": [
            "ghp_" + "a" * 24,
            "gho_" + "b" * 24,
            "ghu_" + "c" * 24,
            "ghs_" + "d" * 24,
            "ghr_" + "e" * 24,
            "github_pat_" + "f" * 24,
        ],
        "an API key of the form sk-…": ["sk-" + "a1" * 12],
        "an AWS access key id": ["AKIA" + "A1" * 8],
        "a Slack token": ["xoxb-" + "1" * 12],
        "a Google API key": ["AIza" + "a1" * 17 + "b"],
        "a private key": ["-----BEGIN RSA PRIVATE KEY-----"],
    }
    for kind, texts in samples.items():
        for text in texts:
            assert shapes(text) == [kind], text
    page = TEXTS["security-secret-references"]
    for word in (
        "`ghp_`",
        "`gho_`",
        "`ghu_`",
        "`ghs_`",
        "`ghr_`",
        "`github_pat_`",
        "`sk-...`",
        "AWS access key id",
        "Slack token",
        "Google API key",
        "private key block",
    ):
        assert word in page, word
    assert assigned("Authorization: Bearer abcdef0123456789abcdef") == ["a bearer token"]
    assert assigned("password=hunter2hunter2") == ["a value assigned to 'password'"]
    for placeholder in (
        "token=xxxxxxxxxx",
        "token=changeme123",
        "token=<token>",
        "token=your-token-here",
        "token=example-value",
    ):
        assert assigned(placeholder) == [], placeholder
    manifests = sorted(
        p.stem
        for p in (ROOT / "openartifact/graph/nodes").glob("*.yaml")
        if "config_texts: true" in p.read_text(encoding="utf-8")
    )
    assert {"http", "code", "script"} <= set(manifests)


# ── the storage ──────────────────────────────────────────────────────


def test_a_value_is_sealed_with_aes_gcm_bound_to_its_name_and_the_key() -> None:
    blob = crypto.encrypt(KEY, "API_KEY", "the-value")
    assert crypto.decrypt(KEY, "API_KEY", blob) == "the-value"
    assert crypto.encrypt(KEY, "API_KEY", "the-value") != blob  # a fresh nonce each time
    with pytest.raises(crypto.SecretUnreadableError):
        crypto.decrypt(KEY, "OTHER_NAME", blob)
    with pytest.raises(crypto.SecretUnreadableError):
        crypto.decrypt("j" * 40, "API_KEY", blob)
    assert len(crypto.derive_key(KEY)) == 32
    assert b"the-value" not in blob
    page = TEXTS["security-storage"]
    for text in ("AES-256", "GCM", "HKDF", "SHA-256", "nonce"):
        assert text in page


def test_the_settings_say_what_the_pages_say(tmp_path: Path) -> None:
    def problems(**given: Any) -> list[str]:
        return Settings(data_dir=tmp_path, _env_file=None, **given).security_problems()  # type: ignore[call-arg]

    storage, access, mistakes = (
        TEXTS[n] for n in ("security-storage", "security-access", "security-mistakes")
    )
    default_key = problems(api_token=TOKEN)
    assert default_key == [
        "OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used (it signs the session cookie)"
    ]
    short = problems(api_token=TOKEN, secret_key="s" * 20)
    assert short == [
        'OPENARTIFACT_SECRET_KEY must have at least 32 characters when an API token is used (it signs the session cookie and encrypts stored credentials; for example: python -c "import secrets; print(secrets.token_hex(32))")'
    ]
    assert problems(api_token="t" * 31, secret_key=KEY) == [
        "OPENARTIFACT_API_TOKEN must have at least 32 characters (for example: openssl rand -hex 32)"
    ]
    open_network = problems(host="0.0.0.0")
    assert len(open_network) == 1 and open_network[0].startswith(
        "The application would listen on '0.0.0.0' (OPENARTIFACT_HOST), not on this machine only, and no access token is set, so everyone who can reach port 2909 could use it. Set OPENARTIFACT_API_TOKEN"
    )
    assert problems(host="0.0.0.0", allow_open_network=True) == []
    assert problems() == []  # loopback without a token starts
    sso = problems(api_token=TOKEN, secret_key=KEY, oidc_issuer="https://sso.example.org")
    assert sso == [
        "OPENARTIFACT_OIDC_CLIENT_ID is missing: single sign-on needs the issuer, the client id and the client secret",
        "OPENARTIFACT_OIDC_CLIENT_SECRET is missing: single sign-on needs the issuer, the client id and the client secret",
        "OPENARTIFACT_OIDC_ALLOWED_EMAILS, OPENARTIFACT_OIDC_ALLOWED_USERS or OPENARTIFACT_OIDC_ALLOWED_GROUPS must name who may sign in with SSO (everyone who gets in may do everything)",
    ]
    no_token = problems(
        oidc_issuer="x", oidc_client_id="y", oidc_client_secret="z", oidc_allowed_users="me"
    )
    assert no_token == [
        "OIDC single sign-on needs OPENARTIFACT_API_TOKEN: the token is what closes the application, the sign-in opens it again"
    ]
    for text in (default_key[0], short[0]):
        assert f"`{text}`" in storage
    assert (
        "`OPENARTIFACT_API_TOKEN must have at least 32 characters (for example: openssl rand -hex 32)`"
        in mistakes
    )
    assert (
        "`OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used (it signs the session cookie)`"
        in mistakes
    )
    assert (
        "`OPENARTIFACT_OIDC_ISSUER is missing: single sign-on needs the issuer, the client id and the client secret`"
        in mistakes
    )
    assert f"`{sso[2]}`" in mistakes
    assert f"`{no_token[0]}`" in access
    assert (
        "(OPENARTIFACT_HOST), not on this machine only, and no access token is set, so everyone who can reach port 2909 could use it. Set OPENARTIFACT_API_TOKEN ...`"
        in mistakes
    )
    with pytest.raises(ConfigurationError, match="must have at least 32 characters"):
        _create_app(Settings(data_dir=tmp_path, api_token="short", secret_key=KEY, _env_file=None))  # type: ignore[call-arg]
    weak = Settings(data_dir=tmp_path, api_token="a" * 40, secret_key="b" * 40, _env_file=None)  # type: ignore[call-arg]
    assert [w.split(" has ")[0] for w in weak.security_warnings()[:2]] == [
        "OPENARTIFACT_API_TOKEN",
        "OPENARTIFACT_SECRET_KEY",
    ]
    assert (
        weak.security_warnings()[-1]
        == "OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is reached by"
    )
    assert f"`{weak.security_warnings()[-1]}`" in access


def test_the_previous_keys_stay_readable_and_rekey_says_what_it_did(
    migrated_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    import sqlite3

    old, new = "o" * 40, "n" * 40
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO secrets (id, name, value, created_at, updated_at) VALUES ('1', 'API_KEY', ?, datetime('now'), datetime('now'))",
            (crypto.encrypt(old, "API_KEY", "value-1"),),
        )
    rotated = migrated_settings.model_copy(update={"secret_key": new, "secret_keys_previous": old})
    assert rotated.secret_key_ring == [new, old]
    assert maintenance.main("rekey", [], rotated) == 0
    assert "rewritten with the current key: 1, already current: 0" in capsys.readouterr().err
    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE secrets SET value = ? WHERE name = 'API_KEY'",
            (crypto.encrypt("x" * 40, "API_KEY", "v"),),
        )
    assert maintenance.main("rekey", [], rotated) == 1
    assert "NOT readable with any key: API_KEY" in capsys.readouterr().err
    with pytest.raises(
        maintenance.MaintenanceError,
        match="OPENARTIFACT_SECRET_KEY is not set to a key of your own",
    ):
        maintenance.rekey(migrated_settings)
    page = TEXTS["security-storage"]
    for text in (
        "rewritten with the current key: N, already current: M",
        "NOT readable with any key: NAME",
        "OPENARTIFACT_SECRET_KEY is not set to a key of your own",
        "OPENARTIFACT_SECRET_KEYS_PREVIOUS",
    ):
        assert text in page


def test_a_key_that_changed_fails_the_node_with_the_message_of_the_page(
    secured: TestClient, migrated_settings: Settings
) -> None:
    import asyncio

    assert _store(secured, "LOST_KEY", "value-to-lose-123").status_code == 201
    other = secured.app.state.secret_store.__class__(  # type: ignore[attr-defined]
        secured.app.state.secret_store._session,  # type: ignore[attr-defined]
        migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "z" * 40}),
    )
    with pytest.raises(Exception, match="Secret LOST_KEY cannot be read: the secret key changed"):
        asyncio.run(other.resolve(["LOST_KEY"]))
    assert "`Secret NAME cannot be read: the secret key changed`" in TEXTS["security-storage"]


def test_an_internal_token_is_a_hash_and_has_the_form_and_the_choices_of_the_page(
    secured: TestClient,
) -> None:
    made = secured.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "ci", "expires_in_seconds": 86400},
    )
    assert made.status_code == 201, made.text
    token = made.json()["token"]
    assert re.fullmatch(r"oa_[0-9a-f]{12}_[A-Za-z0-9_-]+", token)
    assert token not in secured.get("/api/credentials").text
    rotated = secured.post("/api/credentials/ci/rotate", json={})
    states = {t["state"] for t in rotated.json()["credential"]["internal"]["tokens"]}
    assert states == {"current", "grace"}
    assert Settings(_env_file=None).credentials_rotation_grace_seconds == 3600  # type: ignore[call-arg]
    # a token you made may use the application and may not hand out access
    other = secured.post(
        "/api/credentials/internal", json={"type": "api_access_token", "name": "bot"}
    ).json()["token"]
    refused = TestClient(secured.app, headers={"Authorization": f"Bearer {other}"}).post(
        "/api/credentials/external",
        json={"type": "generic_api_key", "name": "NOPE", "fields": {"value": "v"}},
    )
    message = "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not"
    assert (refused.status_code, refused.json()["detail"]) == (403, message)
    assert f"`{message}`" in TEXTS["security-access"]
    mcp = secured.post(
        "/api/credentials/internal", json={"type": "mcp_access_token", "name": "agent"}
    ).json()["token"]
    only_mcp = TestClient(secured.app, headers={"Authorization": f"Bearer {mcp}"})
    assert only_mcp.get("/api/v1/secrets").status_code == 401
    # revoked for good, from the next request
    assert secured.post("/api/credentials/bot/revoke").json()["status"] == "revoked"
    assert (
        TestClient(secured.app, headers={"Authorization": f"Bearer {other}"})
        .get("/api/v1/secrets")
        .status_code
        == 401
    )
    page = TEXTS["security-access"]
    for text in (
        "**API access token**",
        "**MCP access token**",
        "**Generate token**",
        "**Your new token**",
        "**I have copied it**",
        "**Old token still valid**",
        "**Rotate...**",
        "**Revoke...**",
    ):
        assert text in page, text
    en = json.loads((ROOT / "openartifact/i18n/locales/en.json").read_text(encoding="utf-8"))
    for key in (
        "credentials.credentials_page.generate_token",
        "dialog.your_new_token",
        "credentials.i_have_copied_it",
        "credentials.credentials_page.old_token_still_valid",
        "credentials.new_token",
    ):
        assert f"**{en[key]}**" in page, key
    assert "if it is lost, rotate the credential" in en["credentials.copy_the_token_now_it_is"]
    assert "(1 hour by default)" in en["credentials.credentials_page.make_new_token_subject_old"]


# ── sign-in and access ───────────────────────────────────────────────


def test_the_ways_in_say_what_the_page_says(migrated_settings: Settings) -> None:
    page = TEXTS["security-access"]
    with _app(migrated_settings, allowed_hosts="testserver") as open_app:
        refused = open_app.get("/api/v1/secrets")
        assert (refused.status_code, refused.json()["detail"]) == (
            401,
            "The API token is not configured (set OPENARTIFACT_API_TOKEN)",
        )
        assert open_app.get("/api/secrets").status_code == 200
        assert open_app.get("/login", follow_redirects=False).headers["location"] == "/"
        assert open_app.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert "`The API token is not configured (set OPENARTIFACT_API_TOKEN)`" in page
    with _app(
        migrated_settings, api_token=TOKEN, secret_key=KEY, allowed_hosts="testserver"
    ) as app:
        unsigned = app.get("/api/credentials")
        assert (unsigned.status_code, unsigned.json()["detail"]) == (
            401,
            "Sign in or send the API token as 'Authorization: Bearer <token>'",
        )
        assert unsigned.headers["www-authenticate"] == "Bearer"
        wrong = app.get("/api/credentials", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        page_request = app.get(
            "/credentials", headers={"Accept": "text/html"}, follow_redirects=False
        )
        assert page_request.status_code == 303 and page_request.headers["location"].startswith(
            "/login?next="
        )
        assert app.get("/health").status_code == 200
        bad = app.post("/login", data={"token": "nope"}, follow_redirects=False)
        assert bad.status_code == 401 and "That token is not right." in bad.text
        good = app.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
        assert good.status_code == 303
        cookie = good.headers["set-cookie"]
        assert (
            cookie.startswith("oa_session=")
            and "HttpOnly" in cookie
            and "SameSite=strict" in cookie
        )
        assert "Max-Age=2592000" in cookie  # 30 days
        assert app.get("/api/credentials").status_code == 200  # the cookie of the sign-in
        sessions = app.get("/api/sessions")
        assert sessions.status_code == 200 and len(sessions.json()) == 1
        assert sessions.json()[0]["kind"] == "token" and "secret" not in sessions.text
        out = app.post("/logout", follow_redirects=False)
        assert (out.status_code, out.headers["location"]) == (303, "/login")
        assert app.get("/api/credentials").status_code == 401
        events = app.get(
            "/api/security-events", headers={"Authorization": f"Bearer {TOKEN}"}
        ).json()
        actions = [(e["action"], e["outcome"]) for e in events]
        assert ("login.token", "ok") in actions and ("login.token", "refused") in actions
        assert ("logout", "ok") in actions and ("auth.refused", "refused") in actions
        counted = app.get(
            "/api/security-events/refusals", headers={"Authorization": f"Bearer {TOKEN}"}
        ).json()
        assert counted["total"] >= 2 and "login.token" in counted["by_action"]
    for text in (
        "`Sign in or send the API token as 'Authorization: Bearer <token>'`",
        "`That token is not right.`",
        "oa_session",
    ):
        assert text in page, text


def test_a_signed_in_browser_is_ended_by_the_operator_and_the_defaults_are_the_pages(
    migrated_settings: Settings,
) -> None:
    defaults = Settings(_env_file=None)  # type: ignore[call-arg]
    assert (defaults.session_max_days, defaults.session_idle_minutes) == (30, 7 * 24 * 60)
    assert (defaults.security_events_keep_days, defaults.max_request_bytes) == (
        365,
        8 * 1024 * 1024,
    )
    assert (
        defaults.cookie_secure == "auto" and defaults.oidc_scopes == "openid profile email groups"
    )
    assert defaults.oidc_button_label == "Sign in with SSO"
    field = Settings.model_fields
    assert (field["session_max_days"].metadata[0].ge, field["session_max_days"].metadata[1].le) == (
        1,
        365,
    )
    assert field["security_events_keep_days"].metadata[1].le == 3650
    page = TEXTS["security-access"]
    for text in (
        "30 days",
        "10080 minutes",
        "`Sign in with SSO`",
        "`openid profile email groups`",
        "OPENARTIFACT_SESSION_MAX_DAYS",
        "OPENARTIFACT_SESSION_IDLE_MINUTES",
        "1 to 365",
    ):
        assert text in page, text
    with _app(
        migrated_settings, api_token=TOKEN, secret_key=KEY, allowed_hosts="testserver"
    ) as one:
        browser = TestClient(one.app)
        assert (
            browser.post("/login", data={"token": TOKEN}, follow_redirects=False).status_code == 303
        )
        admin = {"Authorization": f"Bearer {TOKEN}"}
        listed = one.get("/api/sessions", headers=admin).json()
        assert len(listed) == 1
        assert one.delete(f"/api/sessions/{listed[0]['id']}", headers=admin).status_code == 204
        assert one.get("/api/sessions", headers=admin).json() == []
        missing = one.delete("/api/sessions/nope", headers=admin)
        assert (missing.status_code, missing.json()["detail"]) == (
            404,
            "There is no active session with this id",
        )
        assert one.delete("/api/sessions", headers=admin).status_code == 204


def test_the_cookie_is_secure_over_https_and_follows_the_setting(
    migrated_settings: Settings,
) -> None:
    from openartifact.security import cookie_name, cookie_secure

    base = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cookie_secure(base, "http") is False and cookie_secure(base, "https") is True
    assert cookie_secure(base.model_copy(update={"cookie_secure": "true"}), "http") is True
    assert cookie_secure(base.model_copy(update={"cookie_secure": "false"}), "https") is False
    assert (cookie_name(False), cookie_name(True)) == ("oa_session", "__Host-oa_session")
    assert "`__Host-oa_session`" in TEXTS["security-access"]


def test_the_host_check_is_as_the_page_says(migrated_settings: Settings) -> None:
    from openartifact.api.hardening import HostCheck

    check = HostCheck(app=None, allowed=["oa.example.com", "*.example.org"])  # type: ignore[arg-type]
    assert check._ok("oa.example.com") and check._ok("a.example.org")
    assert not check._ok("example.org") and not check._ok("evil.example")
    assert HostCheck(app=None, allowed=["*"])._ok("anything")  # type: ignore[arg-type]
    with _app(
        migrated_settings, api_token=TOKEN, secret_key=KEY, allowed_hosts="Oa.Example.com"
    ) as app:
        wrong = app.get(
            "/api/credentials", headers={"Host": "evil.example", "Authorization": f"Bearer {TOKEN}"}
        )
        assert (wrong.status_code, wrong.text) == (400, "Invalid host header")
        right = app.get(
            "/api/credentials",
            headers={"Host": "OA.example.com:2909", "Authorization": f"Bearer {TOKEN}"},
        )
        assert right.status_code == 200
        assert app.get("/health", headers={"Host": "evil.example"}).status_code == 200
    base = Settings(_env_file=None)  # type: ignore[call-arg]
    assert base.effective_host_list == ["localhost", "127.0.0.1", "[::1]"]
    assert base.model_copy(update={"api_token": TOKEN}).effective_host_list == []
    page = TEXTS["security-access"]
    assert "`Invalid host header`" in page and "`localhost`, `127.0.0.1` and `[::1]`" in page
    assert "`*.example.org` matches `a.example.org` but not `example.org` itself" in page


def test_the_other_protections_of_the_page_answer_as_stated(migrated_settings: Settings) -> None:
    with _app(
        migrated_settings, api_token=TOKEN, secret_key=KEY, allowed_hosts="testserver"
    ) as app:
        admin = {"Authorization": f"Bearer {TOKEN}"}
        cross = app.post(
            "/api/secrets/X",
            headers={**admin, "Origin": "https://evil.example"},
            json={"value": "v"},
        )
        assert (cross.status_code, cross.json()["detail"]) == (403, "Cross-origin request refused")
        site = app.post(
            "/api/secrets/X", headers={**admin, "Sec-Fetch-Site": "cross-site"}, json={"value": "v"}
        )
        assert site.json()["detail"] == "Cross-site request refused"
        media = app.post(
            "/api/secrets/X", headers={**admin, "Content-Type": "text/plain"}, content="x"
        )
        assert (media.status_code, media.json()["detail"]) == (
            415,
            "Send the body as application/json",
        )
        big = app.post("/api/secrets/X", headers=admin, content=b"x" * (8 * 1024 * 1024 + 1))
        assert (big.status_code, big.text) == (413, "The request is too large")
        header = app.get("/health").headers
        assert (
            header["x-frame-options"] == "DENY"
            and "default-src 'self'" in header["content-security-policy"]
        )
    page = TEXTS["security-access"]
    for text in (
        "`Cross-origin request refused`",
        "`Cross-site request refused`",
        "`Send the body as application/json`",
        "`413`",
        "OPENARTIFACT_MAX_REQUEST_BYTES",
    ):
        assert text in page, text


def test_the_sign_in_with_a_provider_is_as_the_page_says() -> None:
    from openartifact import oidc

    source = (ROOT / "openartifact/oidc.py").read_text(encoding="utf-8")
    assert oidc.CALLBACK_PATH == "/login/sso/callback"
    assert (
        oidc.STATE_MAX_AGE == 600 and "RS256" in oidc.ALGORITHMS and "HS256" not in oidc.ALGORITHMS
    )
    assert "The sign-in expired or did not start here. Please start again." in source
    assert "This account is not allowed to sign in here." in (
        ROOT / "openartifact/web/routes.py"
    ).read_text(encoding="utf-8")
    page = TEXTS["security-access"]
    for text in (
        "PKCE",
        "/login/sso/callback",
        "ten minutes",
        "`This account is not allowed to sign in here.`",
        "`The sign-in expired or did not start here. Please start again.`",
    ):
        assert text in page, text
    allowed = oidc.Oidc.allowed  # a provider's e-mail counts only when verified
    assert oidc._identity({"sub": "s", "email": "a@b.c", "email_verified": False}).email is None
    assert oidc._identity({"sub": "s", "email": "a@b.c", "email_verified": True}).email == "a@b.c"
    assert callable(allowed)
    for name in (
        "OPENARTIFACT_OIDC_ISSUER",
        "OPENARTIFACT_OIDC_CLIENT_ID",
        "OPENARTIFACT_OIDC_CLIENT_SECRET",
        "OPENARTIFACT_OIDC_ALLOWED_EMAILS",
        "OPENARTIFACT_OIDC_ALLOWED_USERS",
        "OPENARTIFACT_OIDC_ALLOWED_GROUPS",
        "OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY",
        "OPENARTIFACT_OIDC_SCOPES",
        "OPENARTIFACT_OIDC_BUTTON_LABEL",
        "OPENARTIFACT_PUBLIC_URL",
    ):
        assert name in page, name
        assert name.removeprefix("OPENARTIFACT_").lower() in Settings.model_fields, name


def test_everyone_who_gets_in_is_the_one_operator() -> None:
    from openartifact import identity

    for access in ("admin", "session", "open"):
        assert identity.default_resolver(identity.Evidence(access=access)) == identity.OPERATOR
    assert identity.default_resolver(identity.Evidence(access="managed", token_name="x")) is None


# ── protection while running ─────────────────────────────────────────


def test_the_container_of_a_job_has_the_protections_the_page_lists() -> None:
    settings = RunnerSettings(image="openartifact:test", _env_file=None)  # type: ignore[call-arg]
    limits = JobLimits(
        timeout_seconds=30,
        memory_mb=512,
        processes=64,
        cpus=1.0,
        file_mb=64,
        open_files=256,
        output_bytes=65536,
    )
    definition = container_definition(settings, "job1", limits, 250_001, None, None, 0, "code")
    host = definition["HostConfig"]
    assert (host["NetworkMode"], host["ReadonlyRootfs"], host["CapDrop"], host["Privileged"]) == (
        "none",
        True,
        ["ALL"],
        False,
    )
    assert host["SecurityOpt"] == ["no-new-privileges:true"]
    assert host["Memory"] == host["MemorySwap"] == 512 * 1024 * 1024
    assert (host["PidsLimit"], host["NanoCpus"]) == (64, 1_000_000_000)
    assert {u["Name"] for u in host["Ulimits"]} == {"nofile", "fsize", "core", "cpu"}
    assert host["LogConfig"]["Type"] == "none"
    assert "noexec" in host["Tmpfs"]["/tmp"] and "size=256m" in host["Tmpfs"]["/job"]
    assert definition["User"] == "250001:250001"
    assert not any("DATABASE" in e or "TOKEN" in e or "KEY" in e for e in definition["Env"])
    script = container_definition(
        settings, "job2", limits, 250_001, "some-network", None, 0, "script"
    )
    assert (
        script["HostConfig"]["NetworkMode"] == "none"
        and "noexec" in script["HostConfig"]["Tmpfs"]["/job"]
    )
    asked = container_definition(settings, "job3", limits, 250_001, "some-network", None, 0, "code")
    assert asked["HostConfig"]["NetworkMode"] == "some-network"
    assert settings.job_directory_mb == 256
    page = TEXTS["security-running"]
    for text in (
        "every Linux capability dropped",
        "`no-new-privileges`",
        "256 MiB",
        "no swap beyond it",
        "no core dump",
    ):
        assert text in page, text


def test_the_defaults_and_the_messages_of_the_sandbox_are_those_of_the_page() -> None:
    page = TEXTS["security-running"]
    defaults = Settings(_env_file=None)  # type: ignore[call-arg]
    assert (
        defaults.code_nodes_enabled,
        defaults.code_scripts_enabled,
        defaults.code_nodes_without_token,
    ) == (False, True, False)
    assert (defaults.code_runtime, str(defaults.code_runner_socket)) == (
        "sandbox",
        "/run/openartifact-runner/runner.sock",
    )
    assert (
        defaults.code_memory_limit_mb,
        defaults.code_process_limit,
        defaults.code_file_size_limit_mb,
        defaults.code_open_files_limit,
        defaults.code_cpu_limit,
        defaults.code_output_limit_bytes,
    ) == (512, 64, 64, 256, 1.0, 65536)
    assert (defaults.code_network_allowed, defaults.external_agents_network_allowed) == (
        False,
        False,
    )
    assert (defaults.http_allow_private_networks, defaults.llm_allow_private_networks) == (
        False,
        False,
    )
    for name in (
        "OPENARTIFACT_CODE_NODES_ENABLED",
        "OPENARTIFACT_CODE_SCRIPTS_ENABLED",
        "OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN",
        "OPENARTIFACT_CODE_RUNTIME",
        "OPENARTIFACT_CODE_RUNNER_SOCKET",
        "OPENARTIFACT_CODE_MEMORY_LIMIT_MB",
        "OPENARTIFACT_CODE_NETWORK_ALLOWED",
        "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED",
        "OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS",
        "OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS",
        "OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS",
    ):
        assert name in page, name
        assert name.removeprefix("OPENARTIFACT_").lower() in Settings.model_fields, name
    operator = OperatorLimits()
    with pytest.raises(PolicyError) as network:
        policy_for("code", {"network": True}, operator)
    assert (
        network.value.message
        == "This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)"
    )
    assert network.value.kind == "permission_denied"
    with pytest.raises(PolicyError) as secrets:
        policy_for("script", {}, operator, ("KEY",))
    assert secrets.value.message == "A Code node takes no secrets"
    with pytest.raises(PolicyError) as language:
        policy_for("code", {"language": "ruby"}, operator)
    assert language.value.message == "The language 'ruby' cannot run here"
    with pytest.raises(PolicyError) as timeout:
        policy_for("code", {"timeout_seconds": 601}, operator)
    assert timeout.value.message == "The timeout must be 1 to 600 seconds"
    assert policy_for("script", {"network": True, "workspace": "w"}, operator).network is False
    assert policy_for("script", {}, operator).limits.processes <= 16
    for text in (
        "`This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)`",
        "`A Code node takes no secrets`",
        "`The language 'ruby' cannot run here`",
        "`The timeout must be 1 to 600 seconds`",
    ):
        assert text in page, text


async def test_without_a_runner_a_job_fails_and_never_runs_in_the_application(
    tmp_path: Path,
) -> None:
    from openartifact.runtime.base import Job
    from openartifact.runtime.sandbox import SandboxRuntime

    policy = policy_for("code", {}, OperatorLimits())
    outcome = await SandboxRuntime(tmp_path / "no-runner.sock").run(
        Job(policy, "echo hi", "{}", {}, "n")
    )
    assert outcome.error == (
        "The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)"
    )
    assert outcome.error_kind == "unavailable"
    assert f"`{outcome.error}`" in TEXTS["security-running"]


def test_the_messages_of_the_instance_that_switches_commands_off_are_those_of_the_page() -> None:
    from openartifact.engine.executors import CODE_DISABLED_REASON, OPEN_MODE_CODE_REASON

    page = TEXTS["security-running"]
    assert f"`{CODE_DISABLED_REASON}`" in page and f"`{OPEN_MODE_CODE_REASON}`" in page


def test_what_the_security_events_record_is_what_the_page_says(secured: TestClient) -> None:
    assert _store(secured, "AUDIT_KEY", "audit-value-12345").status_code == 201
    assert (
        secured.patch(
            "/api/credentials/AUDIT_KEY", json={"fields": {"value": "audit-value-67890"}}
        ).status_code
        == 200
    )
    assert (
        secured.put("/api/secrets/OTHER_KEY", json={"value": "other-value-123"}).status_code == 201
    )
    listed = secured.get("/api/security-events?limit=500")
    assert listed.status_code == 200
    events = listed.json()
    assert {"at", "actor", "action", "target", "outcome", "detail"} <= set(events[0])
    assert {"credential.created", "credential.updated", "secret.store"} <= {
        e["action"] for e in events
    }
    assert {e["actor"] for e in events} == {"admin"}
    assert "audit-value" not in listed.text and "other-value" not in listed.text
    history = secured.get("/api/credentials/AUDIT_KEY/events").json()
    assert [e["action"] for e in history] == [
        "updated",
        "created",
    ] and "audit-value" not in json.dumps(history)
    assert secured.get("/api/security-events?limit=501").status_code == 422
    page = TEXTS["security-running"]
    for text in (
        "`GET /api/security-events?limit=100`",
        "`GET /api/security-events/refusals`",
        "`GET /api/credentials/NAME/events`",
        "`openartifact.security`",
        "1 to 500",
        "365 days",
    ):
        assert text in page, text
    from openartifact import security_events

    assert (
        security_events.REFUSALS_PER_MINUTE == 30
        and security_events.logger.name == "openartifact.security"
    )
    assert "at most 30 times a minute" in page


def test_a_token_you_made_may_not_read_or_end_sessions_and_events(secured: TestClient) -> None:
    other = secured.post(
        "/api/credentials/internal", json={"type": "api_access_token", "name": "bot"}
    ).json()["token"]
    bot = TestClient(secured.app, headers={"Authorization": f"Bearer {other}"})
    for path in ("/api/sessions", "/api/security-events"):
        assert bot.get(path).status_code == 403, path


# ── the lookup of messages ───────────────────────────────────────────


def _source() -> str:
    parts = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "openartifact").rglob("*.py"))]
    parts.append((ROOT / "openartifact/i18n/locales/en.json").read_text(encoding="utf-8"))
    return re.sub(r"\"\s*\n\s*f?\"", "", "\n".join(parts))  # adjacent string literals are one text


def test_every_message_of_the_lookup_table_is_in_the_application() -> None:
    source = _source()
    rows = [
        line
        for line in TEXTS["security-mistakes"].split("## Refusals at start")[0].splitlines()
        if line.startswith("| `")
    ]
    assert len(rows) >= 20
    for row in rows:
        message = row.split(" | ")[0].removeprefix("| ")
        message = re.sub(r"\s*\(\d{3}\)$", "", message).strip("`")
        piece = max(
            re.split(
                r"\.\.\.|NAME|\bN\b|\$\{secret:NAME\}|<token>|Field \w+:|\(OPENARTIFACT_\w+\)|'Headers'|a GitHub token",
                message,
            ),
            key=len,
        ).strip(" '\"")
        assert piece and piece in source.replace("\\'", "'").replace('\\"', '"'), message
    page_files = TEXTS["security-mistakes"]
    for target in re.findall(r"\]\(([\w-]+\.md)\)", page_files):
        assert (HANDBOOK / target).exists(), target
