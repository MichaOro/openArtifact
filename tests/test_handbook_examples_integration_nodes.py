"""Chapter 10 of the handbook, the integration nodes."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.limits import resolve_size
from tests.github_support import AHEAD_SHA, MAIN_SHA, SIDE_SHA, FakeGithub, github
from tests.github_support import TOKEN as GITHUB_TOKEN
from tests.handbook_examples import Example, check_page, examples, parse_blocks, split_front_matter
from tests.handbook_pipeline_example import Spec, build_action, run_action, step_of
from tests.postgres_support import PgDb, pg

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
SHOP_TOKEN = "shop-token-0123456789"
__all__ = ["github", "pg"]  # fixtures, used by name


def _page(name: str) -> Path:
    return HANDBOOK / f"{name}.md"


class _Shop(BaseHTTPRequestHandler):
    hits: ClassVar[list[tuple[str, str, dict[str, str], bytes]]] = []

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        _Shop.hits.append((self.command, self.path, dict(self.headers.items()), body))
        status: int
        payload: dict[str, Any]
        if self.headers.get("Authorization") != f"Bearer {SHOP_TOKEN}":
            status, payload = 401, {"error": "no token"}
        elif self.path == "/slow":
            time.sleep(3)
            status, payload = 200, {"slow": True}
        elif self.path == "/big":
            status, payload = 200, {"text": "y" * 5000}
        elif self.path.startswith("/status/"):
            status, payload = int(self.path.rsplit("/", 1)[1]), {"error": "as asked"}
        elif self.path == "/items/missing":
            status, payload = 404, {"error": "not found"}
        elif self.path.startswith("/items/"):
            status, payload = (
                200,
                {"id": int(self.path.rsplit("/", 1)[1]), "name": "Widget", "stock": 3},
            )
        elif self.path == "/orders" and self.command == "POST":
            sent = json.loads(body)
            status, payload = (
                201,
                {"created": True, "title": sent["title"], "number": sent["number"]},
            )
        else:
            status, payload = 404, {"error": "unknown"}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _answer  # noqa: N815

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def shop() -> Iterator[str]:
    _Shop.hits = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Shop)
    threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def secured(migrated_settings: Settings) -> Iterator[TestClient]:
    """An instance with an access token, a secret key and the loopback allowed for the calls of nodes (the tests talk to a server of their own)."""
    token = "integration-chapter-token-" + "x" * 20
    settings = migrated_settings.model_copy(
        update={"api_token": token, "secret_key": "k" * 40, "http_allow_private_networks": True}
    )
    with TestClient(_create_app(settings), headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def _aimed(example: Example, host: str, local: str) -> Example:
    """The example of the page, with the made-up host of the page replaced by the server of the test (the page keeps its own text)."""
    for key, text in list(example._settings.items()):
        assert host in text or key.endswith(("headers", "body")), key
        example._settings[key] = text.replace(host, local)
    return example


def check_all(example: Example, run: dict[str, Any]) -> int:
    """Compare every block about a step (output, reason, data) with the step; returns how many there were."""
    seen = 0
    for kind, block in example.observed:
        step = step_of(run, block.attrs["step"])
        if kind == "expected-data":
            got: Any = step["data"]
            assert got == json.loads(block.text), (block.attrs, got)
        else:
            field = "output" if kind == "expected" else "reason"
            assert (step[field] or "").rstrip() == block.text.rstrip(), (block.attrs, step[field])
        seen += 1
    return seen


HTTP = examples(_page("node-http"))
SHOP_HOST = "https://shop.example.org"
GET: Spec = {"Lookup": ("http", {})}
POST: Spec = {"Order": ("http", {"method": "POST"})}
MISSING: Spec = {"Missing": ("http", {})}


@pytest.mark.parametrize(
    ("name", "spec", "title", "status"),
    [
        ("http-get", GET, "Item", "done"),
        ("http-post", POST, "Write the release notes", "done"),
        ("http-missing", MISSING, "Item", "failed"),
    ],
)
def test_the_http_examples_give_what_the_page_states(
    name: str, spec: Spec, title: str, status: str, secured: TestClient, shop: str
) -> None:
    assert secured.put("/api/secrets/SHOP_TOKEN", json={"value": SHOP_TOKEN}).status_code in (
        200,
        201,
    )
    example = _aimed(HTTP[name], SHOP_HOST, shop)
    action = build_action(secured, example, spec, name)
    run = run_action(secured, action, title=title, status=status)
    assert check_all(example, run) >= 1


# ── the messages of the page ─────────────────────────────────────────

SHOP_HEADERS = f"Authorization: Bearer {SHOP_TOKEN}"
#: ``(settings, what the node says, the kind)``: ``{shop}`` is the address of the server of the test.
HTTP_REASONS: list[tuple[dict[str, str], str, str]] = [
    ({"url": ""}, "The URL is empty", "invalid_input"),
    (
        {"url": "ftp://shop.example.org/"},
        "Only http and https addresses are allowed",
        "invalid_input",
    ),
    ({"url": "http:///items"}, "The address has no host", "invalid_input"),
    (
        {"url": "http://user:pw@shop.example.org/"},
        "The address must not contain a user name or password",
        "invalid_input",
    ),
    (
        {"url": "{shop}/items/1", "headers": "no colon"},
        "Header line 1 is not 'Name: value'",
        "invalid_input",
    ),
    (
        {"url": "{shop}/items/1", "headers": "Host: x"},
        "The header 'Host' cannot be set",
        "invalid_input",
    ),
    (
        {"url": "{shop}/items/1", "success_status": "ok"},
        "Use status codes or ranges such as '200-299, 404'",
        "invalid_input",
    ),
    (
        {"url": "${secret:HOST}/items/1"},
        "A secret reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address",
        "invalid_input",
    ),
    (
        {"url": "http://${var.host}/items/1"},
        "a ${node...}, ${var...}, ${card...} or ${now} reference is allowed in the path, the query, the headers and the body, not in the scheme or the host of the address",
        "invalid_input",
    ),
    ({"url": "{shop}/slow", "timeout_seconds": "1"}, "Timeout after 1 s", "timeout"),
    ({"url": "{shop}/status/404"}, "HTTP 404 is not an accepted status (200-299)", "not_found"),
    (
        {"url": "{shop}/status/403"},
        "HTTP 403 is not an accepted status (200-299)",
        "permission_denied",
    ),
    ({"url": "{shop}/status/429"}, "HTTP 429 is not an accepted status (200-299)", "unavailable"),
    ({"url": "{shop}/status/503"}, "HTTP 503 is not an accepted status (200-299)", "unavailable"),
    ({"url": "{shop}/status/302"}, "HTTP 302 is not an accepted status (200-299)", "refused"),
    ({"url": "{shop}/status/404", "success_status": "200-299, 404"}, "", ""),
    ({"url": "http://127.0.0.1:1/"}, "The connection failed (ConnectError)", "unavailable"),
]


@pytest.mark.parametrize(("config", "reason", "kind"), HTTP_REASONS)
async def test_the_messages_of_the_http_node_are_the_ones_the_page_quotes(
    config: dict[str, str], reason: str, kind: str, shop: str
) -> None:
    from openartifact.engine.http_runner import run_http

    settings = {key: value.replace("{shop}", shop) for key, value in config.items()}
    settings.setdefault("headers", SHOP_HEADERS)
    if settings["url"].startswith("http://${var"):
        from openartifact.engine.context import NodeIndex, RunContext, RunView

        view = RunView(RunContext({"vars": {"host": "shop.example.org"}}), NodeIndex())
    else:
        view = None
    secrets = {"HOST": "http://shop.example.org"}
    result = await run_http(
        {**settings, "timeout_seconds": int(settings.get("timeout_seconds", 30))},
        response_limit_bytes=1024 * 1024,
        allow_private_networks=True,
        secrets=secrets,
        view=view,
    )
    if not reason:
        assert result.outcome == "pass"
        return
    assert (result.outcome, result.reason, result.error_kind) == ("fail", reason, kind)
    assert f"`{reason}`" in TEXT_HTTP_PAGE or reason.startswith("HTTP ")


TEXT_HTTP_PAGE = _page("node-http").read_text(encoding="utf-8")


# ── the guard of outgoing requests ───────────────────────────────────

GUARD = _page("integration-nodes-outgoing-guard").read_text(encoding="utf-8")
PRIVATE = "The address is not allowed (private network address)"
METADATA = "The address is not allowed (cloud metadata address)"
UNSPECIFIED = "The address is not allowed (unspecified or multicast address)"
#: ``(host, allowed by the operator, the reason)``: an empty reason is a call that goes through.
ADDRESSES: list[tuple[str, bool, str]] = [
    ("127.0.0.1", False, PRIVATE),
    ("[::1]", False, PRIVATE),
    ("10.1.2.3", False, PRIVATE),
    ("172.16.5.5", False, PRIVATE),
    ("192.168.0.10", False, PRIVATE),
    ("100.64.0.1", False, PRIVATE),
    ("2130706433", False, PRIVATE),
    ("0x7f.1", False, PRIVATE),
    ("[::ffff:10.0.0.1]", False, PRIVATE),
    ("169.254.169.254", False, METADATA),
    ("169.254.169.254", True, METADATA),
    ("168.63.129.16", True, METADATA),
    ("[fd00:ec2::254]", True, METADATA),
    ("[::ffff:169.254.169.254]", True, METADATA),
    ("0.0.0.0", True, UNSPECIFIED),
    ("224.0.0.1", True, UNSPECIFIED),
    ("[::]", True, UNSPECIFIED),
    ("127.0.0.1", True, ""),
]


@pytest.mark.parametrize(("host", "allowed", "reason"), ADDRESSES)
async def test_the_guard_refuses_the_addresses_of_the_page(
    host: str, allowed: bool, reason: str, shop: str
) -> None:
    from openartifact.engine.http_runner import run_http

    port = shop.rsplit(":", 1)[1]
    result = await run_http(
        {"url": f"http://{host}:{port}/items/1", "headers": SHOP_HEADERS},
        response_limit_bytes=1024 * 1024,
        allow_private_networks=allowed,
    )
    if not reason:
        assert result.outcome == "pass"
        return
    assert (result.outcome, result.reason, result.error_kind) == ("fail", reason, "refused")
    assert _Shop.hits == []
    assert f"`{reason}`" in GUARD


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (
            OSError("no such host"),
            "The host name 'gone.example' could not be resolved (getaddrinfo: OSError, no such host)",
        ),
        ([], "The host name 'gone.example' could not be resolved (no address)"),
    ],
)
async def test_a_name_that_cannot_be_resolved_is_refused_with_the_message_of_the_page(
    monkeypatch: pytest.MonkeyPatch, shop: str, answer: Any, reason: str
) -> None:
    import asyncio

    from openartifact.engine.http_runner import run_http

    async def getaddrinfo(host: str, port: int, **kwargs: Any) -> list[Any]:
        if isinstance(answer, Exception):
            raise answer
        found: list[Any] = answer
        return found

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    result = await run_http(
        {"url": "http://gone.example/"}, response_limit_bytes=1024, allow_private_networks=True
    )
    assert (result.outcome, result.reason, result.error_kind) == ("fail", reason, "refused")
    assert "The host name 'NAME' could not be resolved (no address)" in GUARD
    assert "(getaddrinfo: ...)" in GUARD
    assert _Shop.hits == []


async def test_a_host_with_an_at_sign_is_never_written_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from openartifact.engine.http_runner import AddressRefusedError, vetted_addresses

    async def getaddrinfo(host: str, port: int, **kwargs: Any) -> list[Any]:
        return []

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    with pytest.raises(AddressRefusedError) as raised:
        await vetted_addresses("a@b", 80, True)
    assert (
        str(raised.value)
        == "The host name (not shown: it contains '@') could not be resolved (no address)"
    )
    assert "(not shown: it contains '@')" in GUARD


async def test_the_answer_is_cut_at_the_size_limit_of_the_instance(shop: str) -> None:
    from openartifact.engine.http_runner import run_http

    result = await run_http(
        {"url": f"{shop}/big", "headers": SHOP_HEADERS},
        response_limit_bytes=1024,
        allow_private_networks=True,
    )
    assert result.outcome == "pass" and result.data is not None
    assert result.data["truncated"] is True
    assert result.output.endswith("\n[response truncated]")
    assert len(result.output) == 1024 + len("\n[response truncated]")


def test_the_limits_and_names_of_the_page_are_those_of_the_settings() -> None:
    from openartifact.config import Settings

    fields = Settings.model_fields
    assert fields["http_allow_private_networks"].default is False
    assert fields["http_response_limit_bytes"].default == 1024 * 1024
    limits = {type(m).__name__: m for m in fields["http_response_limit_bytes"].metadata}
    assert (limits["Ge"].ge, limits["Le"].le) == (1024, 1024**3)
    assert Settings.model_config["env_prefix"] == "OPENARTIFACT_"
    assert "OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS" in GUARD
    assert "OPENARTIFACT_HTTP_RESPONSE_LIMIT_BYTES" in GUARD


def test_the_metadata_addresses_of_the_page_are_the_ones_of_the_guard() -> None:
    from openartifact.engine.http_runner import MAX_ADDRESSES, METADATA_ADDRESSES

    for address in METADATA_ADDRESSES:
        assert f"`{address}`" in GUARD, address
    assert MAX_ADDRESSES == 4


# ── the GitHub node ──────────────────────────────────────────────────


@pytest.fixture
def hub(secured: TestClient, github: FakeGithub) -> TestClient:
    """The instance with the credential ``GITHUB_TOKEN`` (type GitHub access token) whose server is the fake GitHub of the tests."""
    made = secured.post(
        "/api/credentials/external",
        json={
            "type": "github_pat",
            "name": "GITHUB_TOKEN",
            "fields": {"value": GITHUB_TOKEN, "base_url": github.url},
        },
    )
    assert made.status_code == 201, made.text
    return secured


GITHUB_EXAMPLES: dict[str, tuple[str, Spec, str]] = {
    # name: (page, nodes, status of the run)
    "github-issue": ("node-github-read", {"Issue": ("github", {})}, "done"),
    "github-license": ("node-github-read", {"Licence": ("github", {})}, "done"),
    "github-comment": ("node-github-write", {"Say": ("github", {"allow_comments": True})}, "done"),
    "github-comment-off": ("node-github-write", {"Say": ("github", {})}, "failed"),
    # the reads of the resource Branch run with no switch set (ADR-183 increment 5)
    "github-branch-compare": ("node-github-read", {"Compare": ("github", {})}, "done"),
    "github-branch-get": ("node-github-read", {"Branch": ("github", {})}, "done"),
    "github-branch-update": (
        "node-github-write",
        {"Deliver": ("github", {"allow_branches": True})},
        "done",
    ),
    "github-branch-refused": (
        "node-github-write",
        {"Deliver": ("github", {"allow_branches": True})},
        "failed",
    ),
    "github-branch-default": (
        "node-github-write",
        {"Clean": ("github", {"allow_branches": True})},
        "failed",
    ),
}


@pytest.mark.parametrize("name", sorted(GITHUB_EXAMPLES))
def test_the_github_examples_give_what_the_page_states(
    name: str, hub: TestClient, github: FakeGithub
) -> None:
    page, spec, status = GITHUB_EXAMPLES[name]
    example = examples(_page(page))[name]
    action = build_action(hub, example, spec, name)
    run = run_action(hub, action, status=status)
    assert check_all(example, run) >= 1
    if name == "github-comment":
        assert [(h.method, h.route, h.json()) for h in github.hits] == [
            (
                "POST",
                "/repos/acme/tool/issues/7/comments",
                {"body": "Checked by the pipeline: card 1"},
            )
        ]
        assert github.hits[0].headers["Authorization"] == f"Bearer {GITHUB_TOKEN}"
    if name == "github-comment-off":
        assert github.hits == []
    if name == "github-branch-compare":
        assert [(h.method, h.route) for h in github.hits] == [
            ("GET", "/repos/acme/tool/compare/integration/export...work/41")
        ], "one comparison, one request, no switch"
    if name == "github-branch-get":
        assert [(h.method, h.route) for h in github.hits] == [
            ("GET", "/repos/acme/tool"),
            ("GET", "/repos/acme/tool/branches/work/41"),
        ]
    if name == "github-branch-update":
        assert [(h.method, h.route, h.json() if h.body else None) for h in github.hits] == [
            ("GET", "/repos/acme/tool", None),
            ("GET", "/repos/acme/tool/git/ref/heads/work/41", None),
            (
                "PATCH",
                "/repos/acme/tool/git/refs/heads/integration/export",
                {"sha": AHEAD_SHA, "force": False},
            ),
        ]
        assert github.branches["integration/export"] == AHEAD_SHA
    if name == "github-branch-refused":
        patches = [h.json() for h in github.hits if h.method == "PATCH"]
        assert patches == [{"sha": SIDE_SHA, "force": False}]
        assert github.branches["integration/export"] == MAIN_SHA, "nothing moved"
    if name == "github-branch-default":
        assert [h.method for h in github.hits] == ["GET"], "only the repository was read"
        assert "main" in github.branches


#: ``(operation, settings, the reason, the failure kind, the page that quotes it)``; a ``%s`` is the address limit of the answer.
GITHUB_REASONS: list[tuple[str, dict[str, Any], str, str, str]] = [
    ("Get repository", {"repository": ""}, "The repository is not set", "invalid_input", "read"),
    (
        "Get repository",
        {"repository": "tool"},
        "A repository is written owner/name",
        "invalid_input",
        "read",
    ),
    ("Get issue", {"number": ""}, "The number is not set", "invalid_input", "read"),
    (
        "Get issue",
        {"number": "abc"},
        "A number is a whole number such as 42",
        "invalid_input",
        "read",
    ),
    ("Get file", {"path": "/docs"}, "A path must not start with /", "invalid_input", "read"),
    ("Get file", {"path": "docs/../x"}, "A path must not contain '..'", "invalid_input", "read"),
    (
        "Get repository",
        {"_token": "wrong"},
        "GitHub refused the token (HTTP 401)",
        "permission_denied",
        "read",
    ),
    (
        "Get repository",
        {"repository": "acme/private"},
        "GitHub refused the request (HTTP 403): Resource not accessible by personal access token",
        "permission_denied",
        "read",
    ),
    (
        "Get repository",
        {"repository": "acme/limited"},
        "GitHub rate limit reached; it resets at 2026-11-18T11:06Z",
        "unavailable",
        "read",
    ),
    (
        "Get repository",
        {"repository": "acme/nothing"},
        "Not found, or the token has no access: acme/nothing",
        "not_found",
        "read",
    ),
    (
        "Get file",
        {"path": "nothing.txt"},
        "Not found, or the token has no access: acme/tool",
        "not_found",
        "read",
    ),
    (
        "Get repository",
        {"repository": "acme/moved"},
        "GitHub redirected the request (HTTP 301), for example for a repository that was renamed: use its new name",
        "refused",
        "read",
    ),
    (
        "Get repository",
        {"repository": "acme/huge", "_limit": 1024},
        "The answer of GitHub is larger than the limit of 1024 bytes",
        "refused",
        "read",
    ),
    (
        "Get file",
        {"path": "big.bin"},
        "GitHub does not return files over 1 MB through the contents API",
        "refused",
        "read",
    ),
    (
        "Create comment",
        {"number": "7", "comment": "x"},
        "Create comment is off: turn on 'Allow comments' on the node",
        "permission_denied",
        "write",
    ),
    (
        "Create comment",
        {"number": "7", "comment": " ", "allow_comments": True},
        "The comment is empty",
        "invalid_input",
        "write",
    ),
    (
        "Create issue",
        {"title": "", "allow_issues": True},
        "The title is empty",
        "invalid_input",
        "write",
    ),
    (
        "Create issue",
        {"title": "x" * 257, "allow_issues": True},
        "The title is too long (at most 256 characters)",
        "invalid_input",
        "write",
    ),
    (
        "Edit issue",
        {"number": "7", "allow_issues": True},
        "Edit issue changes nothing: set a title, a text or labels",
        "invalid_input",
        "write",
    ),
    (
        "Update pull request",
        {"number": "9", "allow_pull_requests": True},
        "Update pull request changes nothing: set a title, a text or a base",
        "invalid_input",
        "write",
    ),
    (
        "Update release",
        {"release_id": "5", "allow_releases": True},
        "Update release changes nothing: set a tag, a name or a text",
        "invalid_input",
        "write",
    ),
    (
        "Create pull request",
        {"title": "T", "head": "feature", "allow_pull_requests": True},
        "A pull request needs a head branch and a base branch",
        "invalid_input",
        "write",
    ),
    (
        "Create pull request",
        {"title": "T", "head": "a b", "base": "main", "allow_pull_requests": True},
        "The head branch 'a b' is not a usable git name",
        "invalid_input",
        "write",
    ),
    (
        "Create file",
        {"allow_files": True, "commit_message": "m"},
        "The file path is not set",
        "invalid_input",
        "write",
    ),
    (
        "Create file",
        {"allow_files": True, "path": "a.txt", "commit_message": ""},
        "The commit message is empty",
        "invalid_input",
        "write",
    ),
    (
        "Create file",
        {
            "allow_files": True,
            "path": "a.txt",
            "commit_message": "m",
            "file_content": "x" * 1_000_001,
        },
        "The file is too large (at most 1000000 bytes)",
        "invalid_input",
        "write",
    ),
    ("Create release", {"allow_releases": True}, "The tag is not set", "invalid_input", "write"),
    (
        "Invite user",
        {"allow_invitations": True, "account": "acme"},
        "acme owns the repository and cannot be invited to it",
        "refused",
        "write",
    ),
    (
        "Create pull request",
        {"title": "T", "head": "nothing-new", "base": "main", "allow_pull_requests": True},
        "GitHub answered HTTP 422: Validation Failed (No commits between main and nothing-new)",
        "refused",
        "write",
    ),
    (
        "Get branch",
        {"branch": "nope"},
        "The branch 'nope' does not exist in acme/tool",
        "not_found",
        "read",
    ),
    (
        "Compare branches",
        {"base": "work/41", "head": "nope"},
        "Not found, or the token has no access: 'work/41' or 'nope' in acme/tool",
        "not_found",
        "read",
    ),
    (
        "Compare branches",
        {"base": "main", "head": "octo:feature"},
        "The head 'octo:feature' is neither a full sha nor a usable branch name",
        "invalid_input",
        "read",
    ),
    (
        "Compare branches",
        {"base": "main"},
        "The head is not set",
        "invalid_input",
        "read",
    ),
    (
        "Compare branches",
        {"head": "main"},
        "The base is not set",
        "invalid_input",
        "read",
    ),
    (
        "Delete branch",
        {"allow_branches": True, "branch": "my branch"},
        "The branch 'my branch' is not a usable git name",
        "invalid_input",
        "write",
    ),
    (
        "Create branch",
        {"allow_branches": True, "branch": "work/41", "commit": "main"},
        "The branch 'work/41' already exists in acme/tool",
        "refused",
        "write",
    ),
    (
        "Delete branch",
        {"allow_branches": True, "branch": "nope"},
        "The branch 'nope' does not exist in acme/tool",
        "not_found",
        "write",
    ),
    (
        "Update branch",
        {
            "allow_branches": True,
            "branch": "release",
            "commit": "main",
            "_protected": ("staging", "release"),
        },
        "The branch 'release' is protected by the operator "
        "(OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES) and is never moved or deleted",
        "refused",
        "write",
    ),
    (
        "Update branch",
        {"allow_branches": True, "branch": "integration/export", "commit": "work/52"},
        "The branch 'integration/export' was not moved: it is not a fast-forward "
        "(GitHub: Update is not a fast forward)",
        "refused",
        "write",
    ),
    (
        "Update branch",
        {"allow_branches": True, "branch": "main", "commit": "work/41"},
        "The branch 'main' is the default branch of acme/tool and is never moved or deleted",
        "refused",
        "write",
    ),
]


@pytest.mark.parametrize(("operation", "extra", "reason", "kind", "page"), GITHUB_REASONS)
async def test_the_messages_of_the_github_node_are_the_ones_the_pages_quote(
    operation: str, extra: dict[str, Any], reason: str, kind: str, page: str, github: FakeGithub
) -> None:
    from openartifact.engine.github_runner import run_github

    extra = dict(extra)
    token = extra.pop("_token", GITHUB_TOKEN)
    limit = extra.pop("_limit", 1024 * 1024)
    protected = extra.pop("_protected", ())
    config = {
        "operation": operation,
        "repository": "acme/tool",
        "api_url": github.url,
        "timeout_seconds": 5,
        **extra,
    }
    result = await run_github(
        config,
        token=token,
        operator_allows_private=True,
        response_limit_bytes=limit,
        protected_branches=protected,
    )
    assert (result.outcome, result.reason, result.error_kind) == ("fail", reason, kind)
    text = _page(f"node-github-{page}").read_text(encoding="utf-8")
    shown = reason.replace("1024 bytes", "1048576 bytes") if "larger than" in reason else reason
    assert f"`{shown}`" in text, shown


REPOSITORY = [
    "full_name",
    "description",
    "private",
    "archived",
    "default_branch",
    "language",
    "topics",
    "stars",
    "forks",
    "open_issues",
    "license",
    "html_url",
    "created_at",
    "pushed_at",
]
ISSUE = [
    "number",
    "title",
    "state",
    "author",
    "labels",
    "assignees",
    "comments",
    "created_at",
    "updated_at",
    "closed_at",
    "html_url",
    "body",
]
PULL = [
    *ISSUE,
    *[
        "draft",
        "merged",
        "mergeable",
        "head",
        "head_sha",
        "base",
        "additions",
        "deletions",
        "changed_files",
        "commits",
        "merged_at",
    ],
]
LIST = ["items", "count", "truncated"]
#: ``operation: (settings, the keys of data, the keys of each item of a list)``: what the table of the page says the node leaves.
READS: dict[str, tuple[dict[str, Any], list[str], list[str]]] = {
    "Get repository": ({}, REPOSITORY, []),
    "List issues": ({"state": "all"}, LIST, ISSUE),
    "List pull requests": ({}, LIST, PULL),
    "Get license": ({}, ["name", "spdx_id", "path", "html_url", "content", "truncated"], []),
    "Get profile": (
        {},
        ["health_percentage", "description", "documentation", "files", "updated_at"],
        [],
    ),
    "List popular paths": ({}, LIST, ["path", "title", "count", "uniques"]),
    "List referrers": ({}, LIST, ["referrer", "count", "uniques"]),
    "Get issue": ({"number": "7"}, ISSUE, []),
    "List comments": (
        {"number": "7"},
        LIST,
        ["id", "author", "body", "created_at", "updated_at", "html_url"],
    ),
    "Get pull request": ({"number": "9"}, PULL, []),
    "Get pull request diff": ({"number": "9"}, ["diff", "truncated"], []),
    "List pull request files": (
        {"number": "9"},
        LIST,
        ["filename", "status", "additions", "deletions", "changes", "patch"],
    ),
    "Get file": (
        {"path": "docs/README.md"},
        ["name", "path", "type", "size", "sha", "html_url", "content", "truncated"],
        [],
    ),
    "List organization repositories": ({"account": "acme"}, LIST, REPOSITORY),
    "Get release": (
        {"release_id": "latest"},
        [
            "id",
            "tag",
            "name",
            "draft",
            "prerelease",
            "author",
            "target",
            "created_at",
            "published_at",
            "html_url",
            "body",
        ],
        [],
    ),
    "List releases": (
        {},
        LIST,
        [
            "id",
            "tag",
            "name",
            "draft",
            "prerelease",
            "author",
            "target",
            "created_at",
            "published_at",
            "html_url",
            "body",
        ],
    ),
    "List user repositories": ({"account": "octo"}, LIST, REPOSITORY),
    "Get branch": ({"branch": "work/41"}, ["name", "sha", "protected", "is_default"], []),
    "List branches": ({}, LIST, ["name", "sha", "protected", "is_default"]),
    "Compare branches": (
        {"base": "integration/export", "head": "work/41"},
        ["status", "ahead_by", "behind_by", "merge_base", "files", "truncated"],
        [],
    ),
}


@pytest.mark.parametrize("operation", sorted(READS))
async def test_what_a_reading_operation_leaves_is_what_the_table_of_the_page_says(
    operation: str, github: FakeGithub
) -> None:
    from openartifact.engine.github_runner import run_github

    extra, keys, item_keys = READS[operation]
    config = {"operation": operation, "repository": "acme/tool", "api_url": github.url, **extra}
    result = await run_github(
        config, token=GITHUB_TOKEN, operator_allows_private=True, response_limit_bytes=1024 * 1024
    )
    assert result.outcome == "pass", result.reason
    assert result.data is not None and sorted(result.data) == sorted(keys)
    if item_keys:
        assert sorted(result.data["items"][0]) == sorted(item_keys)
    text = _page("node-github-read").read_text(encoding="utf-8")
    assert f"| {PR_LABELS.get(operation, operation)} |" in text
    for key in item_keys or ([] if keys == LIST else keys):
        assert f"`{key}`" in text, key


PR_LABELS = {
    "Get pull request diff": "Get PR diff (`Get pull request diff`)",
    "List pull request files": "List PR files (`List pull request files`)",
}


def test_every_operation_of_the_manifest_is_on_a_page_of_the_node() -> None:
    import yaml

    manifest = yaml.safe_load(
        (ROOT / "openartifact/graph/nodes/github.yaml").read_text(encoding="utf-8")
    )
    options = next(s for s in manifest["settings"] if s["key"] == "operation")["options"]
    text = "".join(
        _page(f"node-github{part}").read_text(encoding="utf-8") for part in ("", "-read", "-write")
    )
    for operation in options:
        assert operation in text or PR_LABELS.get(operation, "\0") in text, operation


REVIEW_KEYS = ["id", "author", "state", "body", "commit_id", "submitted_at", "html_url"]


async def test_the_review_operations_are_as_the_page_says(github: FakeGithub) -> None:
    from openartifact.engine.github_runner import run_github

    async def run(operation: str, **extra: Any) -> Any:
        config = {
            "operation": operation,
            "repository": "acme/tool",
            "api_url": github.url,
            "number": "9",
            **extra,
        }
        return await run_github(
            config,
            token=GITHUB_TOKEN,
            operator_allows_private=True,
            response_limit_bytes=1024 * 1024,
        )

    text = _page("node-github").read_text(encoding="utf-8")
    got = await run("Get review", review_id="77")
    assert got.data is not None and sorted(got.data) == sorted(REVIEW_KEYS)
    listed = await run("List reviews")
    assert listed.data is not None and sorted(listed.data["items"][0]) == sorted(REVIEW_KEYS)
    off = await run("Create review", body="Fine")
    assert (off.reason, off.error_kind) == (
        "Create review is off: turn on 'Allow reviews' on the node",
        "permission_denied",
    )
    assert f"`{off.reason}`" in text
    empty = await run("Create review", allow_reviews=True, review_event="Comment")
    assert empty.reason == "The text is empty"
    approved = await run("Create review", allow_reviews=True, review_event="Approve")
    assert approved.outcome == "pass" and approved.data is not None
    assert sorted(approved.data) == sorted([*REVIEW_KEYS, "number", "url"])
    assert approved.output == approved.data["url"]
    assert github.hits[-1].json() == {"event": "APPROVE"}
    changes = await run(
        "Create review", allow_reviews=True, review_event="Request changes", body="No"
    )
    assert changes.data is not None and changes.data["state"] == "CHANGES_REQUESTED"
    updated = await run("Update review", allow_reviews=True, review_id="77", body="New text")
    assert updated.data is not None and updated.data["body"] == "New text"
    assert "The text is empty" in text
    for item in (
        "`Comment`",
        "`Approve`",
        "`Request changes`",
        "`Allow reviews`".replace("`", "**"),
    ):
        assert item.replace("**", "") in text or item in text


def test_an_unknown_credential_stops_the_github_node_with_the_message_of_the_page(
    hub: TestClient,
) -> None:
    example = Example(
        "unknown", _page("node-github"), "Trigger.out -> Repo.in\nRepo.pass -> Output.pass", 1
    )
    example._settings.update({"Repo.secret": "NOT_STORED", "Repo.repository": "acme/tool"})
    action = build_action(hub, example, {"Repo": ("github", {})}, "Unknown")
    run = run_action(hub, action, status="failed")
    step = step_of(run, "Repo")
    assert (step["reason"], step["error_kind"]) == (
        "Secret NOT_STORED does not exist",
        "credentials_missing",
    )
    assert "`Secret NAME does not exist`" in _page("node-github").read_text(encoding="utf-8")


# ── the Postgres node ────────────────────────────────────────────────

POSTGRES_PAGE = _page("node-postgres")
POSTGRES_TEXT = POSTGRES_PAGE.read_text(encoding="utf-8")
POSTGRES: dict[str, tuple[Spec, str]] = {
    "pg-read": ({"Find": ("postgres", {"allow_private": True})}, "done"),
    "pg-write": ({"Close": ("postgres", {"allow_private": True, "allow_write": True})}, "done"),
    "pg-readonly": ({"Close": ("postgres", {"allow_private": True})}, "failed"),
}


def _setup_of(page: Path) -> str:
    """The SQL block of the page (no example name): the table the examples need."""
    blocks = parse_blocks(split_front_matter(page.read_text(encoding="utf-8"))[1])
    (sql,) = [block.text for block in blocks if block.language == "sql"]
    return sql


@pytest.mark.parametrize("name", sorted(POSTGRES))
def test_the_postgres_examples_give_what_the_page_states(
    name: str, secured: TestClient, pg: PgDb
) -> None:
    import psycopg

    with psycopg.connect(pg.url, autocommit=True) as conn:
        conn.execute(_setup_of(POSTGRES_PAGE))
    assert secured.put("/api/secrets/TICKETS_DB", json={"value": pg.url}).status_code in (200, 201)
    spec, status = POSTGRES[name]
    example = examples(POSTGRES_PAGE)[name]
    action = build_action(secured, example, spec, name)
    run = run_action(secured, action, status=status)
    assert check_all(example, run) >= 1
    if name == "pg-write":
        assert pg.sql("SELECT status FROM tickets ORDER BY id") == [
            ("closed",),
            ("closed",),
            ("closed",),
        ]
    if name == "pg-readonly":
        assert pg.sql("SELECT status FROM tickets ORDER BY id") == [
            ("open",),
            ("open",),
            ("closed",),
        ]
        assert step_of(run, "Close")["error_kind"] == "permission_denied"


def _kind_of(error: Any) -> str:
    return str(error.kind)


async def test_the_messages_of_the_postgres_node_are_the_ones_the_page_quotes(pg: PgDb) -> None:
    from openartifact.engine.postgres_runner import PostgresError, run_query

    async def says(url: str, sql: str, *values: str, **limits: Any) -> tuple[str, str]:
        with pytest.raises(PostgresError) as raised:
            await run_query(url, sql, values, **{"allow_private": True, **limits})
        return str(raised.value), _kind_of(raised.value)

    wrong = pg.url_as("oa", "not-the-password")
    cases: list[tuple[tuple[str, str], str, str]] = [
        (await says(pg.url, " "), "The query is empty", "invalid_input"),
        (
            await says(pg.url, "SELECT $2", "a"),
            "The query uses $2 but only 1 value is given",
            "invalid_input",
        ),
        (
            await says(pg.url, "SELECT 1", "a", "b"),
            "Value 1 is not used by the query (no $1 in it)",
            "invalid_input",
        ),
        (
            await says("mysql://x", "SELECT 1"),
            "The connection URL must look like postgresql://user:password@host/db",
            "invalid_input",
        ),
        (
            await says(pg.url + "?options=-c%20x%3D1", "SELECT 1"),
            "The connection URL uses 'options', which is not accepted (allowed: host, port, dbname, user, password, sslmode, sslrootcert)",
            "invalid_input",
        ),
        (
            await says("postgresql://u:q9q@x9@127.0.0.1/db", "SELECT 1"),
            "The connection URL has more than one '@': write an '@' in the user name or the password as %40",
            "invalid_input",
        ),
        (
            await says(pg.url, "SELECT 1", allow_private=False),
            "The address is not allowed (private network address)",
            "refused",
        ),
        (
            await says(wrong, "SELECT 1"),
            "Could not connect to the database: the user or the password was refused",
            "unavailable",
        ),
        (
            await says(pg.url, "SELECT * FROM nothing"),
            'relation "nothing" does not exist',
            "not_found",
        ),
        (await says(pg.url, "SELECT pg_sleep(5)", timeout=1), "Timeout after 1 s", "timeout"),
    ]
    for (reason, kind), expected, expected_kind in cases:
        assert expected in reason, reason
        assert kind == expected_kind, (reason, kind)
    assert (await says(pg.url, "SELECT * FROM nothing"))[
        0
    ] == '42P01: relation "nothing" does not exist'
    for shown in (
        "The query is empty",
        "The query uses $2 but only 1 value is given",
        "Value 2 is not used by the query (no $2 in it)",
        "The connection URL must look like postgresql://user:password@host/db",
        "The address is not allowed (private network address)",
        "Could not connect to the database: the user or the password was refused",
        '42P01: relation "nothing" does not exist',
        "Timeout after 30 s",
    ):
        assert f"`{shown}" in POSTGRES_TEXT, shown


def test_a_query_with_a_reference_and_a_secret_in_the_values_are_refused_when_saved(
    secured: TestClient,
) -> None:
    from tests.helpers import graph_url, post

    action = post(secured, "/api/actions", name="Refuse")
    for config, detail in [
        (
            {"query": "SELECT ${var.x}"},
            "Put values in with $1, $2 and the Values list; a ${...} reference is never made part of the query text",
        ),
        (
            {"values": "${secret:TICKETS_DB}"},
            "${secret:NAME} cannot be used in this setting: a secret is not a value of the run",
        ),
    ]:
        answer = secured.post(
            f"{graph_url(action)}/nodes", json={"kind": "postgres", "name": "Q", "config": config}
        )
        assert answer.status_code == 422, answer.text
        assert detail in str(answer.json()), answer.json()
        assert f"`{detail}`" in POSTGRES_TEXT


@pytest.mark.parametrize(
    ("secret", "reason", "kind"),
    [
        (None, "No secret with the connection URL is set", "credentials_missing"),
        ("TICKETS_DB", "Secret TICKETS_DB does not exist", "credentials_missing"),
    ],
)
def test_a_missing_secret_stops_the_postgres_node_with_the_message_of_the_page(
    secret: str | None, reason: str, kind: str, secured: TestClient
) -> None:
    example = Example("secret", POSTGRES_PAGE, "Trigger.out -> Q.in\nQ.pass -> Output.pass", 1)
    example._settings["Q.query"] = "SELECT 1"
    if secret:
        example._settings["Q.secret"] = secret
    action = build_action(secured, example, {"Q": ("postgres", {})}, "Secret")
    step = step_of(run_action(secured, action, status="failed"), "Q")
    assert (step["reason"], step["error_kind"]) == (reason, kind)
    assert f"`{reason}`" in POSTGRES_TEXT


# ── the SQLite node ──────────────────────────────────────────────────

SQLITE_PAGE = _page("node-sqlite")
SQLITE_TEXT = SQLITE_PAGE.read_text(encoding="utf-8")
NOW = "2026-11-25 10:00:00"


@pytest.fixture
def app_db(migrated_settings: Settings) -> Path:
    """The migrated database of the application with three cards (two in the lane backlog, one in done) and the views of the guards."""
    import sqlite3

    from openartifact.engine import guard_views

    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as conn:
        for number, (title, lane) in enumerate(
            [("Card one", "backlog"), ("Card two", "backlog"), ("Card three", "done")], start=1
        ):
            conn.execute(
                "INSERT INTO tasks (id, title, body, status, number, position, created_by, execution_seq, created_at, updated_at) "
                "VALUES (?, ?, '', ?, ?, 0, 'api', 0, ?, ?)",
                (f"t{number}", title, lane, number, NOW, NOW),
            )
    guard_views.install(path)
    return path


async def _sqlite(db: Path, config: dict[str, Any]) -> Any:
    from openartifact.engine.sqlite_runner import application_source, content_source, run_sqlite

    sources = {"app": application_source(db), "app_content": content_source(db)}
    return await run_sqlite(config, sources)


@pytest.mark.parametrize("name", ["sqlite-count", "sqlite-lane"])
async def test_the_sqlite_examples_give_what_the_page_states(name: str, app_db: Path) -> None:
    example = examples(SQLITE_PAGE)[name]
    node_name = next(iter({key.split(".")[0] for key in example.settings()}))
    config = {key.split(".", 1)[1]: text for key, text in example.settings().items()}
    result = await _sqlite(app_db, config)
    assert result.outcome == "pass", result.reason
    (kind, block), *_ = example.observed
    assert kind == "expected" and block.attrs["step"] == node_name
    assert result.output.rstrip() == block.text.rstrip()
    assert sorted(result.data) == ["columns", "row_count", "rows", "truncated"]


SQLITE_REASONS: list[tuple[dict[str, Any], str, str]] = [
    (
        {"query": "SELECT * FROM tasks"},
        "Not allowed here: tasks cannot be read or done by this node (read-only, only the listed views)",
        "permission_denied",
    ),
    (
        {"query": "DELETE FROM tasks"},
        "Not allowed here: a change or another kind of statement cannot be read or done by this node (read-only, only the listed views)",
        "permission_denied",
    ),
    (
        {"query": "EXPLAIN SELECT 1"},
        "Not allowed here: EXPLAIN is not available in this node",
        "permission_denied",
    ),
    (
        {"query": "WITH v_guard_runs AS (SELECT 1) SELECT * FROM v_guard_runs"},
        "Not allowed here: 'v_guard_runs' is named like a view of this data source; a WITH (or any name the statement defines) must have another name",
        "permission_denied",
    ),
    ({"query": "SELECT 1; SELECT 2"}, "One statement only", "invalid_input"),
    ({"query": " "}, "The query is empty", "invalid_input"),
    (
        {"query": "SELECT 1", "blocked": "not a name"},
        "Line 1 of the blocked list is not 'table' or 'table.column'",
        "invalid_input",
    ),
    (
        {"query": "SELECT title FROM v_guard_artifacts", "blocked": "v_guard_artifacts.title"},
        "Not allowed here: v_guard_artifacts cannot be read or done by this node (read-only, only the listed views)",
        "permission_denied",
    ),
]


@pytest.mark.parametrize(("config", "reason", "kind"), SQLITE_REASONS)
async def test_the_messages_of_the_sqlite_node_are_the_ones_the_page_quotes(
    config: dict[str, Any], reason: str, kind: str, app_db: Path
) -> None:
    result = await _sqlite(app_db, config)
    assert (result.outcome, result.reason, result.error_kind) == ("fail", reason, kind), (
        result.reason
    )
    if (
        "v_guard_artifacts" not in reason
    ):  # the table of the page names a blocked column the same way
        assert f"`{reason}`" in SQLITE_TEXT


async def test_the_outside_text_needs_the_other_data_source(app_db: Path) -> None:
    result = await _sqlite(
        app_db,
        {
            "query": "SELECT count(*) AS n FROM v_guard_outside_agent_content",
            "source": "app_content",
        },
    )
    assert result.outcome == "pass" and result.data["rows"] == [{"n": 0}]
    refused = await _sqlite(
        app_db, {"query": "SELECT count(*) AS n FROM v_guard_outside_agent_content"}
    )
    assert refused.outcome == "fail" and refused.reason.startswith("Not allowed here: ")


async def test_a_slow_statement_and_a_missing_source_say_what_the_page_quotes(app_db: Path) -> None:
    slow = await _sqlite(
        app_db,
        {
            "query": "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n",
            "timeout_seconds": 1,
        },
    )
    assert (slow.reason, slow.error_kind) == ("The statement took longer than 1 s", "timeout")
    assert "`The statement took longer than 1 s`" in SQLITE_TEXT
    from openartifact.engine.sqlite_runner import DataSource, run_sqlite

    gone = DataSource("app", "Application data", app_db.parent / "none.db", frozenset())
    missing = await run_sqlite({"query": "SELECT 1"}, {"app": gone})
    assert (missing.reason, missing.error_kind) == (
        "The data source 'app' cannot be opened",
        "unavailable",
    )
    assert "`The data source 'app' cannot be opened`" in SQLITE_TEXT


def test_the_views_of_the_page_are_the_views_of_the_application() -> None:
    from openartifact.engine.guard_views import CONTENT_VIEWS, VIEWS

    for view in VIEWS:
        assert f"| `{view}` |" in SQLITE_TEXT, view
    assert {"v_guard_outside_agent_content"} == CONTENT_VIEWS


def test_the_sqlite_node_is_refused_in_a_pipeline_action_with_the_message_of_the_page(
    secured: TestClient,
) -> None:
    from tests.helpers import graph_url, post

    action = post(secured, "/api/actions", name="Plain")
    answer = secured.post(f"{graph_url(action)}/nodes", json={"kind": "sqlite", "name": "Q"})
    assert answer.status_code == 422, answer.text
    assert "A SQLite can only be used in a guard action" in str(answer.json())
    assert "`A SQLite can only be used in a guard action`" in SQLITE_TEXT
    guard = post(secured, "/api/actions", name="Judge", purpose="guard")
    made = secured.post(f"{graph_url(guard)}/nodes", json={"kind": "sqlite", "name": "Q"})
    assert made.status_code in (200, 201), made.text


# ── the pages as a whole ─────────────────────────────────────────────

PAGES = {
    "integration-nodes": 1000,
    "integration-nodes-outgoing-guard": 1010,
    "node-http": 1020,
    "node-github": 1030,
    "node-github-read": 1031,
    "node-github-write": 1032,
    "node-postgres": 1040,
    "node-sqlite": 1050,
}


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_of_every_page_follows_the_contract(page: str) -> None:
    meta = check_page(_page(page))
    assert (meta["id"], meta["order"], meta["since"]) == (page, PAGES[page], "0.1.0")


def test_the_chapter_page_lists_every_page_and_the_index_and_the_task_index_name_it() -> None:
    chapter = _page("integration-nodes").read_text(encoding="utf-8")
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    for page in PAGES:
        assert f"({page}.md)" in index or (
            page == "integration-nodes" and "(integration-nodes.md)" in index
        )
        if page != "integration-nodes":
            assert f"({page}.md)" in chapter, page
    assert "## 10 Integration nodes" in index
    assert "(integration-nodes.md)" in (HANDBOOK / "task-index.md").read_text(encoding="utf-8")


def _settings(kind: str) -> dict[str, dict[str, Any]]:
    import yaml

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
    for entry in (
        found.values()
    ):  # the length of a content text as its value at the default sizes (ADR-178 addendum 3)
        if "max_length" in entry:
            entry["max_length"] = resolve_size(entry["max_length"])
    return found


def test_the_defaults_limits_and_groups_of_the_pages_are_those_of_the_manifests() -> None:
    import yaml

    http, github, postgres, sqlite = (
        _settings(k) for k in ("http", "github", "postgres", "sqlite")
    )
    for settings in (http, github, postgres, sqlite):
        timeout = settings["timeout_seconds"]
        assert (timeout["minimum"], timeout["maximum"], timeout["default"]) == (1, 120, 30)
    assert http["method"]["options"] == ["GET", "POST", "PUT", "PATCH", "DELETE"]
    assert http["success_status"]["default"] == "200-299"
    for settings in (postgres, sqlite):
        rows = settings["max_rows"]
        assert (rows["minimum"], rows["maximum"], rows["default"]) == (1, 1000, 100)
        assert settings["query"]["max_length"] == 100000
    assert (github["limit"]["minimum"], github["limit"]["maximum"], github["limit"]["default"]) == (
        1,
        100,
        30,
    )
    assert github["permission"]["options"] == ["pull", "triage", "push", "maintain"]
    assert github["lock_reason"]["options"] == ["resolved", "off-topic", "too heated", "spam"]
    assert github["commit_message"]["max_length"] == 100000
    assert github["secret"]["credential_types"] == ["github_pat"]
    assert github["secret"]["type"] == "credential" and postgres["secret"]["max_length"] == 64
    assert sqlite["source"]["options"] == ["app", "app_content"]
    assert sqlite["blocked"]["level"] == "optional" and sqlite["max_rows"]["level"] == "optional"
    groups = {}
    for kind in ("http", "github", "postgres", "sqlite"):
        manifest = yaml.safe_load(
            (ROOT / f"openartifact/graph/nodes/{kind}.yaml").read_text(encoding="utf-8")
        )
        groups[kind] = (manifest["label"], manifest["menu"]["group"])
    assert groups == {
        "http": ("HTTP request", "Core"),
        "github": ("GitHub", "Apps and data"),
        "postgres": ("Postgres", "Apps and data"),
        "sqlite": ("SQLite", "Apps and data"),
    }
    assert yaml.safe_load(
        (ROOT / "openartifact/graph/nodes/sqlite.yaml").read_text(encoding="utf-8")
    )["purposes"] == ["guard"]
    write_switches = {key for key in github if key.startswith("allow_")}
    from openartifact.engine.github_runner import WRITE_SWITCHES

    assert {key for key, _ in WRITE_SWITCHES.values()} == write_switches
    write_page = _page("node-github-write").read_text(encoding="utf-8")
    review_page = _page("node-github").read_text(encoding="utf-8")
    for operation, (key, label) in WRITE_SWITCHES.items():
        page = review_page if "review" in operation else write_page
        assert f"`{key}`" in page or f"**{label}**" in page, (operation, key)
        assert operation in page, operation
    assert len(WRITE_SWITCHES) == 18


async def test_the_types_of_the_values_are_as_the_page_says(pg: PgDb) -> None:
    from openartifact.engine.postgres_runner import run_query

    result = await run_query(
        pg.url,
        "SELECT 1 AS n, 'x'::text AS t, true AS b, NULL::int AS z, 1.50::numeric AS d, "
        "TIMESTAMP '2026-01-02 03:04:05' AS ts, DATE '2026-01-02' AS day, '\\x4142'::bytea AS raw, "
        "'00000000-0000-4000-8000-000000000000'::uuid AS id, ARRAY[1,2] AS arr, '{\"a\": 1}'::jsonb AS doc, 1 AS n",
        allow_private=True,
    )
    assert result.columns == [
        "n",
        "t",
        "b",
        "z",
        "d",
        "ts",
        "day",
        "raw",
        "id",
        "arr",
        "doc",
        "n_2",
    ]
    assert result.rows == [
        {
            "n": 1, "t": "x", "b": True, "z": None, "d": "1.50", "ts": "2026-01-02T03:04:05",
            "day": "2026-01-02", "raw": "\\x4142", "id": "00000000-0000-4000-8000-000000000000",
            "arr": [1, 2], "doc": {"a": 1}, "n_2": 1,
        }
    ]  # fmt: skip
    assert result.row_count == 1 and result.truncated is False
