"""Chapter 22 of the handbook, ``docs/handbook/operation*.md``: operation and administration.

The tables of environment variables are checked field by field against :class:`openartifact.config.Settings` (name, default, range), the
runner's table against :class:`openartifact.runtime.runner.RunnerSettings`, and what the pages quote (start messages, the health answer, the
commands of the program, backup and restore) is what the code answers.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

import pytest
from fastapi.testclient import TestClient
from pydantic.fields import FieldInfo

from openartifact.config import Settings
from tests.handbook_examples import check_page

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"

#: The settings a page does not list: they exist for the tests of the handbook and of the assistant and are never set in a deployment.
UNLISTED = {"handbook_test_base", "assistant_github_test_base"}


def page_text(stem: str) -> str:
    return (HANDBOOK / f"{stem}.md").read_text(encoding="utf-8")


def default_cell(value: Any) -> str:
    """How a table shows a default: ``empty`` for an empty text, else the value in backticks (``true``, ``30``, ``/data``)."""
    if value == "":
        return "empty"
    if isinstance(value, bool):
        return f"`{str(value).lower()}`"
    if isinstance(value, float):
        return f"`{value:g}`"
    return f"`{value}`"


def allowed_cell(field: FieldInfo) -> str:
    """What a table says a value may be: its type, and for a number its range."""
    kind = field.annotation
    if kind is bool:
        return "true or false"
    if get_origin(kind) is Literal:
        return "one of " + ", ".join(str(item) for item in get_args(kind))
    bounds: dict[str, Any] = {}
    for meta in field.metadata:
        for key in ("ge", "gt", "le", "pattern"):
            if getattr(meta, key, None) is not None:
                bounds[key] = getattr(meta, key)
    if "pattern" in bounds:
        return "a version, three numbers with dots"
    if kind in (int, float):
        low = f"more than {bounds['gt']:g}" if "gt" in bounds else f"{bounds['ge']:g}"
        return f"{low} to {bounds['le']:g}"
    return "a path" if kind is Path else "text"


def table_rows(text: str) -> dict[str, list[str]]:
    """The rows of the tables of a page by the variable in the first cell: ``{'OPENARTIFACT_PORT': [cells after the first]}``."""
    rows: dict[str, list[str]] = {}
    for line in text.splitlines():
        found = re.match(r"\|\s*`(OPENARTIFACT_[A-Z0-9_]+)`\s*\|(.*)\|\s*$", line)
        if found:
            rows[found.group(1)] = [cell.strip() for cell in found.group(2).split("|")]
    return rows


def expected_row(name: str, field: FieldInfo) -> list[str]:
    return [default_cell(field.default), allowed_cell(field)]


def settings_rows(stems: list[str]) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for stem in stems:
        rows.update(table_rows(page_text(stem)))
    return rows


def run_cli(*args: str, env: dict[str, str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    """The program of the page, started as ``python -m openartifact.cli`` with a clean environment."""
    return subprocess.run(
        [sys.executable, "-m", "openartifact.cli", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT), **env},
        timeout=60,
        check=False,
    )


def check_chapter_pages() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(HANDBOOK.glob("operation*.md")):
        found[path.stem] = check_page(path)
    return found


def as_json(text: str) -> Any:
    return json.loads(text)


# ── the front matter and the set of pages ────────────────────────────────────────────────────────

PAGES = (
    "operation",
    "operation-install",
    "operation-config",
    "operation-config-code",
    "operation-settings",
    "operation-backup",
    "operation-update",
    "operation-maintenance",
    "operation-proxy",
)


def test_the_pages_of_the_chapter_follow_the_contract_and_its_order_numbers() -> None:
    found = check_chapter_pages()
    assert sorted(found) == sorted(PAGES)
    assert found["operation"]["order"] == 2200
    for stem, meta in found.items():
        assert meta["id"] == stem
        assert 2200 <= meta["order"] <= 2299, stem
        assert meta["since"] == "0.1.0"
    orders = [found[stem]["order"] for stem in PAGES[1:]]
    assert orders == sorted(set(orders)), (
        "the order of the pages follows the list of the chapter page"
    )
    chapter = page_text("operation")
    cover = page_text("index")
    for stem in PAGES[1:]:  # the chapter page names every page of the chapter
        assert f"]({stem}.md)" in chapter, stem
    for stem in PAGES:
        assert f"]({stem}.md)" in cover, stem


# ── the tables of settings are the fields of the settings ───────────────────────────────────────


def test_every_setting_has_a_row_with_its_default_and_its_range() -> None:
    rows = settings_rows(["operation-config", "operation-config-code"])
    for name, field in Settings.model_fields.items():
        key = f"OPENARTIFACT_{name.upper()}"
        if name in UNLISTED:
            assert key not in rows
            continue
        assert key in rows, f"{key} has no row"
        assert rows[key][:2] == expected_row(name, field), key
        assert rows[key][2], f"{key} says nothing"
    own = {k for k in rows if not k.startswith("OPENARTIFACT_RUNNER_")}
    assert len(own) == len(Settings.model_fields) - len(UNLISTED)


def test_the_settings_the_pages_leave_out_are_those_of_the_tests() -> None:
    assert {
        name for name, field in Settings.model_fields.items() if field.default is None
    } == UNLISTED
    source = (ROOT / "openartifact" / "config.py").read_text()
    assert source.count("Never set in a deployment") == len(UNLISTED)
    assert (
        "Two more are used by the tests of the product and are never set in an installation."
        in page_text("operation-config")
    )


def test_the_values_of_the_log_level_and_the_cookie_are_what_the_settings_accept() -> None:
    assert (
        allowed_cell(Settings.model_fields["log_level"])
        == "one of DEBUG, INFO, WARNING, ERROR, CRITICAL"
    )
    assert allowed_cell(Settings.model_fields["cookie_secure"]) == "one of auto, true, false"
    assert Settings(_env_file=None, log_level="debug").log_level == "DEBUG"  # type: ignore[call-arg,arg-type]
    assert Settings(_env_file=None, LOG_LEVEL="warning").log_level == "WARNING"  # type: ignore[call-arg]


def _known_names() -> set[str]:
    from openartifact.runtime.runner import RunnerSettings

    known = {f"OPENARTIFACT_{name.upper()}" for name in Settings.model_fields}
    known |= {f"OPENARTIFACT_RUNNER_{name.upper()}" for name in RunnerSettings.model_fields}
    shipped = (ROOT / "deploy" / "docker-compose.yml").read_text() + (
        ROOT / "deploy" / ".env.example"
    ).read_text()
    known |= set(re.findall(r"OPENARTIFACT_[A-Z][A-Z0-9_]*[A-Z0-9]", shipped))
    return known


def test_every_variable_the_pages_name_exists() -> None:
    known = _known_names()
    named: set[str] = set()
    for stem in PAGES:
        text = re.sub(
            r"OPENARTIFACT_[A-Z_]*_\*", "", page_text(stem)
        )  # a family such as OPENARTIFACT_CODE_*
        named |= set(re.findall(r"OPENARTIFACT_[A-Z][A-Z0-9_]*[A-Z0-9]", text))
    assert named - known == {"OPENARTIFACT_API_TOCKEN"}  # the example of a misspelt name


def test_the_misspelt_name_of_the_example_is_reported_with_the_real_one() -> None:
    from openartifact.startup_findings import unknown_settings

    found = unknown_settings(["OPENARTIFACT_API_TOCKEN"])
    assert len(found) == 1
    assert "OPENARTIFACT_API_TOKEN" in found[0].message
    texts = json.loads((ROOT / "openartifact/i18n/locales/en.json").read_text())
    assert texts["findings.headline_unknown_setting"] == "Unknown setting {subject}"
    assert "Did you mean {suggestion}?" in texts["findings.detail_unknown_suggestion"]
    assert "`Unknown setting OPENARTIFACT_API_TOCKEN`" in page_text("operation-config")
    assert "`Did you mean OPENARTIFACT_API_TOKEN?`" in page_text("operation-config")


def test_a_value_of_the_wrong_type_stops_the_start_with_the_name_of_the_setting() -> None:
    from pydantic import ValidationError

    try:
        Settings(_env_file=None, port="abc")  # type: ignore[call-arg,arg-type]
    except ValidationError as error:
        assert "1 validation error for Settings" in str(error)
        assert "port" in str(error)
    else:  # pragma: no cover
        raise AssertionError("a port that is no number was accepted")
    assert "1 validation error for Settings" in page_text("operation-config")
    assert "1 validation error for Settings" in page_text("operation-install")


# ── the runner ───────────────────────────────────────────────────────────────────────────────────

RUNNER_NAMES = {
    "scope", "max_parallel", "memory_max_mb", "agent_timeout_max_seconds", "network", "workspaces",
    "processes_max", "cpus_max", "timeout_max_seconds", "file_max_mb", "open_files_max",
    "output_max_bytes", "job_directory_mb",
}  # fmt: skip
RUNNER_PASSED = {
    "scope",
    "max_parallel",
    "memory_max_mb",
    "agent_timeout_max_seconds",
    "network",
    "workspaces",
}


def test_the_runner_tables_are_the_settings_of_the_runner() -> None:
    from openartifact.runtime.runner import RunnerSettings

    rows = table_rows(page_text("operation-config-code"))
    runner = {k: v for k, v in rows.items() if k.startswith("OPENARTIFACT_RUNNER_")}
    assert {k.removeprefix("OPENARTIFACT_RUNNER_").lower() for k in runner} == RUNNER_NAMES
    compose = (ROOT / "deploy" / "docker-compose.yml").read_text()
    for name in RUNNER_NAMES:
        field = RunnerSettings.model_fields[name]
        cells = runner[f"OPENARTIFACT_RUNNER_{name.upper()}"]
        assert cells[0] == default_cell(field.default), name
        if field.annotation in (int, float):
            assert cells[1] == allowed_cell(field), name
        assert (f"      OPENARTIFACT_RUNNER_{name.upper()}:" in compose) == (
            name in RUNNER_PASSED
        ), name
    for name, value in (
        ("MEMORY_MAX_MB", "2048"),
        ("AGENT_TIMEOUT_MAX_SECONDS", "1800"),
        ("MAX_PARALLEL", "4"),
    ):
        assert f"OPENARTIFACT_RUNNER_{name}: ${{OPENARTIFACT_RUNNER_{name}:-{value}}}" in compose
    assert "env_file" not in compose.split("  runner:")[1].split("  egress-proxy:")[0]


def test_the_floors_of_a_job_are_the_profiles_of_the_policy() -> None:
    from openartifact.runtime.policy import PROFILES

    agent, install = PROFILES["external_agent"], PROFILES["external_install"]
    assert (agent.floor_memory_mb, agent.floor_processes, agent.floor_file_mb) == (2048, 256, 256)
    assert (agent.floor_open_files, agent.floor_output_bytes) == (1024, 1024 * 1024)
    assert (install.floor_memory_mb, install.floor_processes, install.floor_file_mb) == (
        512,
        0,
        1024,
    )
    assert (install.floor_open_files, install.floor_output_bytes) == (0, 64 * 1024)
    text = page_text("operation-config-code")
    assert "| Coding agent | 2048 MiB | 256 | 256 MiB | 1024 | 1 MiB |" in text
    assert (
        "| Installing a coding-agent program | 512 MiB | no floor | 1024 MiB | no floor | 64 KiB |"
        in text
    )


def test_the_messages_of_the_runner_are_those_of_its_code() -> None:
    # the runner is not started here: starting it talks to the Docker daemon
    source = (ROOT / "openartifact" / "runtime" / "runner.py").read_text()
    page = page_text("operation-config-code")
    for sentence in (
        "is below the %d MiB that an agent job needs at least: such a job gets only the ceiling, whatever OPENARTIFACT_CODE_MEMORY_LIMIT_MB asks for, and may be stopped for its memory",
        "The image %s is not on this Docker host: every job will fail",
        "OPENARTIFACT_RUNNER_AGENT_PROXY is set, but {reason}",
    ):
        assert sentence in source.replace('"\n                "', ""), sentence
    assert (
        "is below the 2048 MiB that an agent job needs at least: such a job gets only the ceiling, whatever OPENARTIFACT_CODE_MEMORY_LIMIT_MB asks for, and may be stopped for its memory"
        in page
    )
    assert "The image ... is not on this Docker host: every job will fail" in page
    assert "OPENARTIFACT_RUNNER_AGENT_PROXY is set, but the network ... is not internal" in page


# ── starting: the messages of a start that fails, the health answer, the lock ───────────────────


def _free_port() -> int:
    """A port nobody listens on (the machine may run an OpenArtifact of its own on 2909)."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _quoted(page: str, *parts: str) -> None:
    text = page_text(page)
    for part in parts:
        assert part in text, f"{page} does not quote: {part}"


def test_a_start_on_a_network_address_without_a_token_says_what_the_page_quotes(
    tmp_path: Path,
) -> None:
    from openartifact.start_check import problem

    settings = Settings(_env_file=None, host="0.0.0.0", data_dir=tmp_path)  # type: ignore[call-arg]
    message = problem(settings)
    assert message is not None
    start = "OpenArtifact cannot start: The application would listen on '0.0.0.0' (OPENARTIFACT_HOST), not on this machine only, and no access token is set, "
    assert f"OpenArtifact cannot start: {message}".startswith(start)
    _quoted("operation-install", "`" + start)
    assert "set OPENARTIFACT_ALLOW_OPEN_NETWORK=true" in message
    assert settings.model_copy(update={"allow_open_network": True}).open_network_problem() is None


def test_the_security_refusals_of_a_start_are_those_of_the_page() -> None:
    short = Settings(_env_file=None, api_token="short")  # type: ignore[call-arg]
    problems = short.security_problems()
    assert (
        "OPENARTIFACT_API_TOKEN must have at least 32 characters (for example: openssl rand -hex 32)"
        in problems
    )
    assert any(
        p.startswith(
            "OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used"
        )
        for p in problems
    )
    shorter = Settings(_env_file=None, api_token="t" * 32, secret_key="k" * 31)  # type: ignore[call-arg]
    assert any(
        "OPENARTIFACT_SECRET_KEY must have at least 32 characters" in p
        for p in shorter.security_problems()
    )
    _quoted(
        "operation-install",
        "OPENARTIFACT_API_TOKEN must have at least 32 characters",
        "OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used",
        "`change-me-in-production`",
    )


def test_the_check_before_the_server_names_the_port_the_directory_and_the_database(
    tmp_path: Path,
) -> None:
    import socket
    import sqlite3

    from openartifact.start_check import code_revisions, problem

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    port = holder.getsockname()[1]
    try:
        taken = problem(Settings(_env_file=None, port=port, data_dir=tmp_path))  # type: ignore[call-arg]
    finally:
        holder.close()
    assert taken == (
        f"Port {port} is already in use on 127.0.0.1. Another program (maybe another OpenArtifact) uses it. "
        "Stop it or set OPENARTIFACT_PORT to a free port."
    )
    _quoted(
        "operation-install",
        "`OpenArtifact cannot start: Port 2909 is already in use on 127.0.0.1. ...`",
    )

    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        not_writable = problem(Settings(_env_file=None, data_dir=locked))  # type: ignore[call-arg]
    finally:
        locked.chmod(0o700)
    assert not_writable is not None and not_writable.startswith(
        f"The data directory {locked} is not writable for this user. Fix its permissions or set OPENARTIFACT_DATA_DIR"
    )
    _quoted(
        "operation-install",
        "`OpenArtifact cannot start: The data directory /data is not writable for this user. ...`",
    )

    head, _ = code_revisions() or ("", ())
    behind = tmp_path / "behind"
    behind.mkdir()
    for revision, expected in (
        (
            "0001",
            f"The database is not up to date (revision 0001, expected {head}). Run: alembic upgrade head",
        ),
        (
            "zzzz",
            f"The database comes from a newer version of OpenArtifact (revision zzzz, this version knows up to {head}). ",
        ),
    ):
        with sqlite3.connect(behind / "openartifact.db") as db:
            db.execute("DROP TABLE IF EXISTS alembic_version")
            db.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
            db.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
        found = problem(Settings(_env_file=None, data_dir=behind, port=_free_port()))  # type: ignore[call-arg]
        assert found is not None and found.startswith(expected), found
    assert found is not None and found.endswith(
        "Update OpenArtifact, or use a data directory of this version (OPENARTIFACT_DATA_DIR)."
    )
    _quoted(
        "operation-install",
        "OpenArtifact cannot start: The database is not up to date (revision ..., expected ...). Run: alembic upgrade head",
        "OpenArtifact cannot start: The database comes from a newer version of OpenArtifact ...",
    )
    _quoted(
        "operation-update",
        "OpenArtifact cannot start: The database is not up to date (revision ..., expected ...). Run: alembic upgrade head",
        "OpenArtifact cannot start: The database comes from a newer version of OpenArtifact (revision ..., this version knows up to ...). Update OpenArtifact, or use a data directory of this version (OPENARTIFACT_DATA_DIR).",
    )


@pytest.mark.slow(reason="runs every migration of the application on a new database")
def test_a_native_start_does_not_create_the_tables_and_the_migration_does(tmp_path: Path) -> None:
    import sqlite3

    from openartifact.start_check import DatabaseState, code_revisions, database_state, problem

    settings = Settings(_env_file=None, data_dir=tmp_path, port=_free_port())  # type: ignore[call-arg]
    assert problem(settings) is None  # a data directory without a database passes the check
    head, known = code_revisions() or (None, ())
    assert database_state(tmp_path / "openartifact.db", head, known)[0] is DatabaseState.NEW
    env = {"OPENARTIFACT_DATA_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-m", "openartifact.migrate"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT), **env},
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    with sqlite3.connect(tmp_path / "openartifact.db") as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (head,)
    assert database_state(tmp_path / "openartifact.db", head, known)[0] is DatabaseState.OK
    usage = run_cli("help", env=env)
    assert "usage: openartifact [COMMAND [ARGS...]]" in usage.stdout
    text = page_text("operation-install")
    for sentence in (
        "A native start does not create the tables",
        "`python -m openartifact.migrate`",
    ):
        assert sentence in text


def test_the_entrypoint_says_what_the_page_quotes() -> None:
    script = (ROOT / "scripts" / "docker-entrypoint.sh").read_text()
    for sentence in (
        "ERROR: The data directory is in use by another OpenArtifact process. Aborting startup.",
        "ERROR: Database migration failed. Aborting startup.",
    ):
        assert sentence in script
    assert "python -m openartifact.process_lock python -m openartifact.migrate" in script
    assert "exit 3" in script
    from openartifact import process_lock

    assert process_lock.REFUSED_STATUS == 3 and process_lock.LOCK_FILENAME == "openartifact.lock"
    for sentence in (
        "ERROR: The data directory is in use by another OpenArtifact process. Aborting startup.",
        "ERROR: Database migration failed. Aborting startup.",
        "`openartifact.lock`",
    ):
        _quoted("operation-install", sentence)
        _quoted("operation-update", "ERROR: Database migration failed. Aborting startup.")


def test_the_health_answer_is_the_one_of_the_page(client: TestClient) -> None:
    from openartifact import version

    found = client.get("/health", headers={"Host": "some.other.name"})
    assert found.status_code == 200
    assert found.json() == {
        "status": "ok",
        "application": "OpenArtifact",
        "version": version.__version__,
        "uptime_status": "running",
    }
    block = re.search(r"```json\n(\{\"status\".*?)\n```", page_text("operation-install"), re.S)
    assert block is not None
    shown = json.loads(block.group(1))
    shown["version"] = version.__version__  # the page shows the version of its day
    assert shown == found.json()
    info = client.get("/api/info").json()
    assert info["environment"] == "production" and info["version"] == version.__version__


def test_the_compose_file_has_the_services_volumes_and_ports_of_the_page() -> None:
    import yaml

    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    assert set(compose["services"]) == {"openartifact", "runner", "agent-image", "egress-proxy"}
    assert compose["services"]["egress-proxy"]["profiles"] == ["egress"]
    assert compose["services"]["agent-image"]["entrypoint"] == ["true"]
    app = compose["services"]["openartifact"]
    assert app["ports"] == [
        "${OPENARTIFACT_BIND:-127.0.0.1}:${OPENARTIFACT_PUBLISHED_PORT:-2909}:${OPENARTIFACT_PORT:-2909}"
    ]
    assert (app["pids_limit"], app["mem_limit"], app["restart"], app["env_file"]) == (
        256,
        "1g",
        "unless-stopped",
        ".env",
    )
    assert "openartifact-data:/data" in app["volumes"]
    assert set(compose["volumes"]) == {
        "openartifact-data",
        "runner-socket",
        "agent-tools",
        "relay-socket",
    }
    assert (
        compose["volumes"]["agent-tools"]["name"]
        == "${OPENARTIFACT_AGENT_TOOLS_VOLUME:-openartifact-agent-tools}"
    )
    health = app["healthcheck"]
    assert (health["interval"], health["timeout"], health["retries"], health["start_period"]) == (
        "30s",
        "10s",
        3,
        "30s",
    )
    assert (
        "image" in compose["services"]["runner"]
        and compose["services"]["runner"]["network_mode"] == "none"
    )
    text = page_text("operation-install")
    for cell in (
        "`openartifact`",
        "`runner`",
        "`agent-image`",
        "`egress-proxy`",
        "`openartifact-data`",
        "`runner-socket`",
        "`agent-tools`",
        "`127.0.0.1:2909`",
    ):
        assert cell in text, cell
    for variable, default in (
        ("OPENARTIFACT_BIND", "127.0.0.1"),
        ("OPENARTIFACT_PUBLISHED_PORT", "2909"),
        ("OPENARTIFACT_TAG", "latest"),
    ):
        assert f"${{{variable}:-{default}}}" in (ROOT / "deploy" / "docker-compose.yml").read_text()
        assert f"| `{variable}` | `{default}` |" in text
    assert Settings.model_fields["host"].default == "127.0.0.1" and Settings.model_fields[
        "data_dir"
    ].default == Path("/data")
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "ENV OPENARTIFACT_HOST=0.0.0.0" in dockerfile and "chmod 0700 /data" in dockerfile


# ── the commands of the program, backup and restore ─────────────────────────────────────────────


def test_the_commands_of_the_page_are_the_commands_of_the_program(tmp_path: Path) -> None:
    env = {"OPENARTIFACT_DATA_DIR": str(tmp_path)}
    listed = run_cli("help", env=env).stdout
    commands = re.findall(r"^  (\w+)\s", listed.split("commands:")[1], re.M)
    assert commands == ["registry", "rekey", "backup", "restore", "external"]
    table = page_text("operation-maintenance")
    for name in commands:
        assert f"| `{name}" in table, name
    from openartifact import cli

    assert cli.HELP_WORDS == ("help", "--help", "-h")
    assert "(also `--help` and `-h`)" in table
    external = (ROOT / "openartifact" / "external_cli.py").read_text()
    for sub in ("status", "install", "ping"):
        assert re.search(rf'add_parser\(\s*"{sub}"', external) and f"external {sub}" in table
    # a word that is no command starts the server: here the start is refused on the way (a network address, no token), which proves it
    started = run_cli("backp", env={**env, "OPENARTIFACT_HOST": "0.0.0.0"})
    assert started.returncode == 2 and "OpenArtifact cannot start:" in started.stderr
    assert "**A word that is not a command starts the server.**" in table


def test_the_exit_status_and_the_usage_of_a_command_are_those_of_the_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from openartifact import maintenance

    settings = Settings(_env_file=None, data_dir=tmp_path)  # type: ignore[call-arg]
    assert maintenance.main("backup", [str(tmp_path / "x.db")], settings) == 1
    assert (
        capsys.readouterr().err
        == f"openartifact backup: There is no database at {tmp_path / 'openartifact.db'}\n"
    )
    assert maintenance.main("backup", [], settings) == 2
    assert (
        capsys.readouterr().err
        == "usage: openartifact [rekey | backup TARGET|- | restore SOURCE]\n"
    )
    table = page_text("operation-maintenance")
    assert "usage: openartifact [rekey | backup TARGET|- | restore SOURCE]" in table
    assert "`openartifact backup: There is no database at ...`" in table
    assert "| `0` |" in table and "| `3` |" in table


def test_a_backup_and_a_restore_say_what_the_page_quotes(
    migrated_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from openartifact import maintenance
    from openartifact.start_check import code_revisions

    target = tmp_path / "out" / "backup.db"
    target.parent.mkdir()
    assert maintenance.main("backup", [str(target)], migrated_settings) == 0
    assert capsys.readouterr().err == f"backup written and checked: {target}\n"
    assert target.stat().st_mode & 0o777 == 0o600
    assert maintenance.main("backup", [str(target)], migrated_settings) == 1
    assert capsys.readouterr().err == f"openartifact backup: {target} exists: give a new file\n"
    # the file alone is a whole database: it passes the check without its helper files
    alone = tmp_path / "alone.db"
    alone.write_bytes(target.read_bytes())
    maintenance._check(alone)
    head = (code_revisions() or ("", ()))[0]
    assert maintenance.main("restore", [str(alone)], migrated_settings) == 0
    assert (
        capsys.readouterr().err
        == f"restored (revision {head}); the next start migrates it forward\n"
    )
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"junk" * 100)
    empty = tmp_path / "empty.db"
    sqlite_empty = sqlite3_empty(empty)
    assert sqlite_empty.exists()
    for source, message in (
        (junk, f"openartifact restore: {junk} is not a SQLite database ("),
        (
            empty,
            f"openartifact restore: {empty} holds no OpenArtifact database (no migration revision)\n",
        ),
    ):
        assert maintenance.main("restore", [str(source)], migrated_settings) == 1
        assert capsys.readouterr().err.startswith(message)
    page = page_text("operation-backup")
    for quoted in (
        "`backup written and checked: <path>`",
        "`openartifact backup: ... exists: give a new file`",
        "`restored (revision 0105); the next start migrates it forward`",
        "`openartifact restore: ... is not a SQLite database (...)`",
        "`openartifact restore: ... holds no OpenArtifact database (no migration revision)`",
        "`openartifact backup: There is no database at ...`",
    ):
        assert quoted in page, quoted


def sqlite3_empty(path: Path) -> Path:
    import sqlite3

    sqlite3.connect(path).close()
    return path


def test_a_restore_of_a_newer_backup_is_refused_and_the_page_says_so(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    import sqlite3

    from openartifact import maintenance

    newer = tmp_path / "newer.db"
    maintenance.backup(migrated_settings, str(newer))
    with sqlite3.connect(newer) as db:
        db.execute("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(
        maintenance.MaintenanceError,
        match=r"^The backup is at revision 9999, which this version does not know: use the newer version$",
    ):
        maintenance.restore(migrated_settings, newer)
    page = page_text("operation-backup")
    assert (
        "`openartifact restore: The backup is at revision ..., which this version does not know: use the newer version`"
        in page
    )
    assert "which this version does not know: use the newer version" in page_text(
        "operation-update"
    )


def test_a_restore_while_the_application_runs_is_refused(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    from openartifact import maintenance

    backup = tmp_path / "b.db"
    maintenance.backup(migrated_settings, str(backup))
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time; from pathlib import Path; from openartifact import process_lock\n"
            "with process_lock.hold(Path(sys.argv[1])):\n    print('held', flush=True); time.sleep(60)",
            str(migrated_settings.data_dir),
        ],
        stdout=subprocess.PIPE,
        cwd=ROOT,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == b"held"
        from openartifact.exceptions import ConfigurationError

        with pytest.raises(
            ConfigurationError,
            match=r"^The data directory .* is in use by another OpenArtifact process ",
        ):
            maintenance.restore(migrated_settings, backup)
    finally:
        holder.kill()
        holder.wait()
        if holder.stdout is not None:
            holder.stdout.close()
    page = page_text("operation-backup")
    assert (
        "`openartifact restore: The data directory ... is in use by another OpenArtifact process ...`"
        in page
    )


def test_the_token_message_of_a_restore_and_the_rekey_messages_are_those_of_the_code(
    migrated_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    from openartifact import maintenance

    source = (ROOT / "openartifact" / "maintenance.py").read_text()
    assert (
        "managed token(s) of the backup are active again: revoke under Credentials what was revoked since"
        in source
    )
    assert (
        "`... managed token(s) of the backup are active again: revoke under Credentials what was revoked since`"
        in page_text("operation-backup")
    )
    default_key = migrated_settings.model_copy(update={"secret_key": "change-me-in-production"})
    assert maintenance.main("rekey", [], default_key) == 1
    assert (
        capsys.readouterr().err
        == "openartifact rekey: OPENARTIFACT_SECRET_KEY is not set to a key of your own\n"
    )
    own = migrated_settings.model_copy(update={"secret_key": "k" * 40})
    assert maintenance.main("rekey", [], own) == 0
    assert capsys.readouterr().err == "rewritten with the current key: 0, already current: 0\n"
    text = page_text("operation-maintenance")
    for quoted in (
        "`openartifact rekey: OPENARTIFACT_SECRET_KEY is not set to a key of your own`",
        "`openartifact rekey: The data directory ... is in use by another OpenArtifact process ...`",
        "NOT readable with any key: NAME",
    ):
        assert quoted in text or quoted.strip("`") in text, quoted


def test_what_a_backup_holds_is_in_the_database_and_nothing_else_is_in_the_data_directory() -> None:
    """Every use of the data directory in the code is the database file, the lock, the check of the directory, a command of the operator or the
    throw-away copies of a GitHub MCP node (ADR-166), which the page names."""
    allowed_files = {
        "openartifact/config.py", "openartifact/maintenance.py", "openartifact/process_lock.py",
        "openartifact/start_check.py", "openartifact/startup_findings.py", "openartifact/migrate.py",
    }  # fmt: skip
    outside: list[str] = []
    for path in (ROOT / "openartifact").rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if (
                ".data_dir" not in line
                or relative in allowed_files
                or line.lstrip().startswith("#")
            ):
                continue
            if "database_filename" in line or "process_lock.hold(" in line:
                continue
            # the throw-away copies of a GitHub MCP node, removed with it (ADR-166): the page says so
            if "github_copy.FOLDER" in line:
                continue
            outside.append(f"{relative}:{number}: {line.strip()}")
    assert outside == []
    assert "`github-copies`" in page_text("operation-backup")


# ── updating: what a restart does ───────────────────────────────────────────────────────────────

TOKEN = "operation-token-0123456789abcdef0123"
BEARER = {"Authorization": f"Bearer {TOKEN}"}


def test_a_restart_ends_a_running_execution_as_the_page_says(migrated_settings: Settings) -> None:
    from openartifact.app import _create_app
    from tests.helpers import make_task, slow_pipeline

    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=BEARER) as client:
        pipeline = slow_pipeline(client)
        card = make_task(client)
        started = client.post(f"/api/tasks/{card['id']}/run", json={"pipeline_id": pipeline["id"]})
        assert started.status_code in (200, 201), started.text
        running = client.get("/api/v1/executions", params={"status": "running"}).json()
        assert running["total"] == 1  # what the page tells the operator to look at before an update
    with TestClient(_create_app(settings), headers=BEARER) as client:
        assert client.get("/api/v1/executions", params={"status": "running"}).json()["total"] == 0
        ended = client.get(
            "/api/v1/executions", params={"end_cause": "any", "acknowledged": "false"}
        ).json()
        assert ended["total"] == 1
        item = ended["items"][0]
        assert (item["status"], item["note"], item["end_cause"]) == (
            "stopped",
            "Interrupted by restart",
            "restart",
        )
        health = client.get("/health")
        assert health.status_code == 200
    text = page_text("operation-update")
    for quoted in (
        "`GET /api/v1/executions?status=running`",
        "`GET /api/v1/executions?end_cause=any&acknowledged=false`",
        "**`Interrupted by restart`**",
    ):
        assert quoted in text, quoted


def test_the_window_of_the_executions_the_system_ended_has_the_words_of_the_page() -> None:
    texts = json.loads((ROOT / "openartifact/i18n/locales/en.json").read_text())
    assert texts["uncontrolled.title"] == "Executions the system ended ({count})"
    for key, word in (
        ("uncontrolled.open", "Open"),
        ("uncontrolled.rerun", "Rerun"),
        ("uncontrolled.acknowledge", "Acknowledge"),
        ("uncontrolled.show_in_overview", "Show in the overview"),
        ("uncontrolled.acknowledge_all", "Acknowledge all"),
    ):
        assert texts[key] == word
        assert f"**{word}**" in page_text("operation-update")
    assert "`Executions the system ended (3)`" in page_text("operation-update")
    from openartifact.engine import runner

    assert runner.INTERRUPTED_NOTE == "Interrupted by restart" and runner.END_RESTART == "restart"


def test_the_reload_of_an_old_page_and_the_forward_only_migration_are_as_the_page_says() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert len(script.get_heads()) == 1
    assert (ROOT / "scripts" / "docker-entrypoint.sh").read_text().count(
        "openartifact.migrate"
    ) == 1
    update = page_text("operation-update")
    assert "`python -m openartifact.migrate`" in update
    releases = page_text("releases")
    assert "### Update notes" in releases and "Update notes" in update


# ── the settings pages ──────────────────────────────────────────────────────────────────────────


def test_the_tabs_sections_and_labels_of_the_settings_are_those_of_the_application() -> None:
    import yaml

    texts = json.loads((ROOT / "openartifact/i18n/locales/en.json").read_text())
    page = page_text("operation-settings")
    for key, label in (
        ("nav.settings.label", "Settings"),
        ("nav.providers.label", "LLM providers"),
        ("nav.credentials.label", "Credentials"),
        ("nav.personal.label", "Personal"),
        ("settings.personal_page.tab_general", "General"),
        ("settings.personal_page.tab_storage", "Data storage"),
        ("settings.personal_page.tab_execution", "Execution"),
        ("settings.personal_page.tab_runtimes", "Runtimes"),
        ("settings.assistant.tab", "Assistant"),
        ("run_limits.steps_per_execution", "Steps per execution"),
        ("run_limits.time_limit_per_execution", "Time limit per execution"),
        ("run_limits.items_per_list", "Items per list"),
        ("run_limits.rounds_per_repeat", "Rounds per Repeat"),
        ("run_limits.workbench_files", "Workbench files"),
        ("run_limits.workbench_file_size", "Workbench file size"),
        ("run_limits.workbench_total_size", "Workbench total size"),
        ("run_limits.runs_at_the_same_time", "Runs at the same time:"),
        ("storage.preview", "Preview"),
        ("storage.clean_now", "Clean now"),
        ("storage.shrink", "Shrink database"),
        ("settings.handbook.update", "Update handbook"),
        ("settings.runtimes.install", "Install"),
        ("settings.personal_page.saved", "Saved."),
    ):
        assert texts[key] == label, key
        assert label in page, label
    form = yaml.safe_load((ROOT / "openartifact/ui/forms/personal.yaml").read_text())
    tab_of = {s["title"]: s["tab"] for s in form["sections"]}
    assert tab_of == {
        "Display": "general", "Execution": "general", "Notifications": "general",
        "Weighted quota": "general", "Data storage": "storage",
    }  # fmt: skip
    for title in ("Display", "Execution", "Notifications", "Weighted quota"):
        assert f"**{title}**" in page
    labels = {f["label"] for s in form["sections"] for f in s["fields"]}
    for label in (
        "Show the emergency stop",
        "Limit parallel executions",
        "Decimal separator",
        "Executions kept per artifact",
        "Clean automatically",
    ):
        assert label in labels and label in page, label
    from openartifact.ui.regions import settings as regions

    assert [key for key, _ in regions.TABS] == [
        "general",
        "storage",
        "execution",
        "runtimes",
        "assistant",
    ]
    assert "Update handbook" in page and "codeload.github.com" in page
    assert "`/settings/run-limits`" in page


def test_the_old_address_of_the_run_limits_leads_to_the_execution_tab(client: TestClient) -> None:
    found = client.get("/settings/run-limits", follow_redirects=False)
    assert (found.status_code, found.headers["location"]) == (303, "/settings/personal#execution")
    assert client.get("/settings/personal").status_code == 200
    assert client.get("/settings/providers").status_code == 200
    assert client.get("/settings/credentials").status_code == 200


def test_the_runs_at_the_same_time_is_the_operators_number(client: TestClient) -> None:
    limits = client.get("/api/settings/run-limits").json()
    assert limits["max_concurrent_runs"] == client.app.state.settings.max_concurrent_runs  # type: ignore[attr-defined]
    assert "`OPENARTIFACT_MAX_CONCURRENT_RUNS`" in page_text("operation-settings")


# ── the log ─────────────────────────────────────────────────────────────────────────────────────


def test_a_log_line_has_the_form_of_the_page_and_masks_the_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import logging

    from openartifact.logging_config import configure_logging

    configure_logging("INFO", secrets=["a-token-of-some-length-0123456789"])
    try:
        logging.getLogger("openartifact.lifecycle").info(
            "token=a-token-of-some-length-0123456789 seen"
        )
        logging.getLogger("openartifact.lifecycle").debug("not shown at INFO")
        line = capsys.readouterr().out.strip()
    finally:
        logging.getLogger("openartifact").handlers.clear()
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4} \[INFO    \] openartifact\.lifecycle: token=\*\*\* seen",
        line,
    ), line
    text = page_text("operation-maintenance")
    assert (
        "2026-12-07T09:30:00+0000 [INFO    ] openartifact.lifecycle: Starting OpenArtifact 0.6.0 on 127.0.0.1:2909"
        in text
    )
    for level in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        assert level in text
    assert get_args(Settings.model_fields["log_level"].annotation) == (
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    )


def test_the_start_of_the_log_says_the_version_and_the_warnings_of_the_page(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import asyncio
    import logging
    from types import SimpleNamespace

    from openartifact import lifecycle
    from openartifact.version import __version__

    class Core:
        def summary(self) -> str:
            return "registry"

    settings = Settings(_env_file=None, code_nodes_enabled=True, code_runtime="unsandboxed")  # type: ignore[call-arg]
    app: Any = SimpleNamespace(state=SimpleNamespace(settings=settings, core=Core()))
    with caplog.at_level(logging.INFO, logger="openartifact.lifecycle"):
        asyncio.run(lifecycle.start_warnings(app))
    lines = [record.getMessage() for record in caplog.records]
    assert f"Starting OpenArtifact {__version__} on 127.0.0.1:2909" in lines
    assert "Environment: production" in lines and "Logging level: INFO" in lines
    assert any(line.startswith("Using default SECRET_KEY") for line in lines)
    assert any(line.startswith("No OPENARTIFACT_API_TOKEN: the web interface") for line in lines)
    assert any("OPENARTIFACT_CODE_RUNTIME is unsandboxed" in line for line in lines)


# ── behind a reverse proxy ──────────────────────────────────────────────────────────────────────


def _app_client(settings: Settings, **changes: Any) -> TestClient:
    from openartifact.app import _create_app

    return TestClient(
        _create_app(settings.model_copy(update=changes)), base_url="http://oa.example.com"
    )


def test_the_host_check_answers_as_the_proxy_page_says(migrated_settings: Settings) -> None:
    changes = {
        "api_token": TOKEN,
        "secret_key": "k" * 40,
        "allowed_hosts": "oa.example.com, *.example.org",
    }
    with _app_client(migrated_settings, **changes) as client:
        assert client.get("/health").status_code == 200
        refused = client.get("/api/tasks", headers={**BEARER, "Host": "evil.example.net"})
        assert (refused.status_code, refused.text) == (400, "Invalid host header")
        assert (
            client.get("/api/tasks", headers={**BEARER, "Host": "a.example.org"}).status_code == 200
        )
        assert client.get("/health", headers={"Host": "evil.example.net"}).status_code == 200
    text = page_text("operation-proxy")
    assert "Invalid host header" in text and "`*.example.org` allows every name under it" in text


def test_the_cross_origin_guard_and_the_body_limit_answer_as_the_page_says(
    migrated_settings: Settings,
) -> None:
    changes = {
        "api_token": TOKEN,
        "secret_key": "k" * 40,
        "allowed_hosts": "oa.example.com, 127.0.0.1",
        "max_request_bytes": 1024,
    }
    with _app_client(migrated_settings, **changes) as client:
        base = {**BEARER, "Content-Type": "application/json"}
        # a proxy that sends its own address as Host while the browser's Origin names the public name
        moved_host = client.post(
            "/api/lanes",
            headers={**base, "Host": "127.0.0.1:2909", "Origin": "https://oa.example.com"},
            json={"title": "x"},
        )
        assert moved_host.status_code == 403
        assert moved_host.json() == {"detail": "Cross-origin request refused"}
        other_site = client.post(
            "/api/lanes", headers={**base, "Sec-Fetch-Site": "cross-site"}, json={"title": "x"}
        )
        assert other_site.json() == {"detail": "Cross-site request refused"}
        too_large = client.post(
            "/api/lanes", headers=base, content=b'{"title": "' + b"x" * 2000 + b'"}'
        )
        assert (too_large.status_code, too_large.text) == (413, "The request is too large")
    text = page_text("operation-proxy")
    for quoted in (
        "`Cross-origin request refused`",
        "`Cross-site request refused`",
        "`The request is too large`",
    ):
        assert quoted in text, quoted
    from openartifact.api.hardening import UPLOAD_BODY_LIMIT

    assert UPLOAD_BODY_LIMIT == 15 * 1024 * 1024 and "up to 15 MiB" in text


def test_a_secure_cookie_is_named_with_the_host_prefix_and_hsts_is_sent(
    migrated_settings: Settings,
) -> None:
    changes = {
        "api_token": TOKEN,
        "secret_key": "k" * 40,
        "allowed_hosts": "oa.example.com",
        "cookie_secure": "true",
    }
    with _app_client(migrated_settings, **changes) as client:
        answer = client.get("/health")
        assert answer.headers["strict-transport-security"] == "max-age=31536000"
        signed_in = client.post(
            "/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False
        )
        assert "__Host-oa_session" in signed_in.headers["set-cookie"]
    changes["cookie_secure"] = "auto"
    with _app_client(migrated_settings, **changes) as client:
        assert "strict-transport-security" not in client.get("/health").headers
        signed_in = client.post(
            "/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False
        )
        assert (
            "__Host-oa_session" not in signed_in.headers["set-cookie"]
            and "oa_session=" in signed_in.headers["set-cookie"]
        )
    text = page_text("operation-proxy")
    assert "`__Host-oa_session`" in text and "`Strict-Transport-Security: max-age=31536000`" in text


def test_the_event_stream_asks_the_proxy_not_to_buffer_and_pings_every_fifteen_seconds(
    client: TestClient,
) -> None:
    import asyncio
    import inspect

    from starlette.requests import Request

    from openartifact.api.events import stream_events
    from openartifact.events import event_stream

    request = Request({"type": "http", "headers": [], "app": client.app})
    response = asyncio.run(stream_events(request, client.app.state.event_bus))  # type: ignore[attr-defined]
    assert response.headers["x-accel-buffering"] == "no"
    assert response.media_type == "text/event-stream"
    assert inspect.signature(event_stream).parameters["heartbeat"].default == 15.0
    text = page_text("operation-proxy")
    assert "`: ping`" in text and "`X-Accel-Buffering: no`" in text and "every 15 seconds" in text
    assert Settings.model_fields["max_sse_subscribers"].default == 50
    assert "Too many open event streams" in text and "(50)" in text


def test_the_forwarded_addresses_are_read_by_the_server_from_its_own_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uvicorn

    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    assert uvicorn.Config("openartifact.app:create_app").forwarded_allow_ips == "127.0.0.1,::1"
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.0.0.5")
    assert uvicorn.Config("openartifact.app:create_app").forwarded_allow_ips == "10.0.0.5"
    assert "The default is `127.0.0.1,::1`" in page_text("operation-proxy")
    assert "FORWARDED_ALLOW_IPS" not in {f"{k}" for k in Settings.model_fields}


def test_the_warning_about_an_empty_list_of_hosts_is_the_one_of_the_page() -> None:
    settings = Settings(_env_file=None, api_token="t" * 32, secret_key="k" * 40)  # type: ignore[call-arg]
    expected = "OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is reached by"
    assert expected in settings.security_warnings()
    assert f"`{expected}`" in page_text("operation-proxy") and f"`{expected}`" in page_text(
        "operation-config"
    )
