"""The deployment around the relay's socket (ADR-184, increment 3): one named volume, read-write in the application, named to the runner, which shows it
read-only to the agent jobs that ask. No host path, no port and no network rule is involved; what a job does with the volume is tested in ``tests/sandbox``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "deploy" / "docker-compose.yml"
#: The directory of the relay's socket in the application's container: the default ``OPENARTIFACT_RELAY_SOCKET`` is ``/run/openartifact-relay/relay.sock``.
SOCKET_DIRECTORY = "/run/openartifact-relay"
DEFAULT_NAME = "openartifact-relay-socket"


def _compose() -> dict[str, Any]:
    data = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_volume_is_named_by_one_variable_with_a_default_and_the_runner_is_told_the_same_name() -> (
    None
):
    compose = _compose()
    assert compose["volumes"]["relay-socket"] == {
        "name": f"${{OPENARTIFACT_RELAY_VOLUME:-{DEFAULT_NAME}}}"
    }
    assert (
        compose["services"]["runner"]["environment"]["OPENARTIFACT_RUNNER_RELAY_VOLUME"]
        == f"${{OPENARTIFACT_RELAY_VOLUME:-{DEFAULT_NAME}}}"
    )  # the runner names the volume to Docker by its real name, so compose must not prefix it


def test_the_application_has_the_volume_read_write_at_the_directory_of_the_relays_socket() -> None:
    volumes = _compose()["services"]["openartifact"]["volumes"]
    assert f"relay-socket:{SOCKET_DIRECTORY}" in volumes  # no :ro: the application makes the socket
    assert "runner-socket:/run/openartifact-runner:ro" in volumes  # the other socket is as it was


def test_no_other_service_mounts_the_volume_the_runner_only_names_it_to_docker() -> None:
    services = _compose()["services"]
    for name, service in services.items():
        mounted = [v for v in service.get("volumes", []) if str(v).startswith("relay-socket")]
        assert bool(mounted) == (name == "openartifact"), name
    # the runner has the Docker socket and the runner's own socket and nothing of the relay: a job's mount is Docker's doing
    assert not [
        v for v in services["runner"]["volumes"] if "relay" in str(v) or SOCKET_DIRECTORY in str(v)
    ]


def test_the_relay_adds_no_port_no_host_path_and_no_network_to_the_file() -> None:
    compose = _compose()
    app = compose["services"]["openartifact"]
    assert app["ports"] == [
        "${OPENARTIFACT_BIND:-127.0.0.1}:${OPENARTIFACT_PUBLISHED_PORT:-2909}:${OPENARTIFACT_PORT:-2909}"
    ]
    assert "networks" not in app and compose["services"]["runner"]["network_mode"] == "none"
    assert set(compose["networks"]) == {"agents", "agents-egress", "egress-out"}
    # every entry of the volumes of the two services is a named volume or the Docker socket: nothing of the relay is a path of the host
    for entry in [*app["volumes"], *compose["services"]["runner"]["volumes"]]:
        source = str(entry).split(":")[0]
        if "relay" in source:
            assert re.fullmatch(r"[a-z][a-z-]*", source), entry


def test_the_image_has_the_directory_for_a_new_volume_to_take_owner_and_mode() -> None:
    """A new named volume takes owner and mode of the directory in the image: without it the volume would be root's, and the application (user 1000) could not
    make its socket. Mode 0755: a job's user id is random, and it passes through the directory to the socket."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    runtime = dockerfile.split("AS runtime", 1)[1]
    assert re.search(
        rf"mkdir -p {SOCKET_DIRECTORY} && chown openartifact:openartifact {SOCKET_DIRECTORY} && chmod 0755 {SOCKET_DIRECTORY}",
        runtime,
    )
    assert runtime.index(SOCKET_DIRECTORY) < runtime.index("USER openartifact")


def test_the_variable_is_in_the_example_file_and_the_readme_and_is_not_a_setting_of_the_application() -> (
    None
):
    example = (ROOT / "deploy" / ".env.example").read_text(encoding="utf-8")
    assert (
        f"# OPENARTIFACT_RELAY_VOLUME={DEFAULT_NAME}" in example
    )  # commented out: the default is fine
    readme = (ROOT / "deploy" / "README.md").read_text(encoding="utf-8")
    assert "volume `relay-socket`" in readme and "`OPENARTIFACT_RELAY_VOLUME`" in readme
    assert "OPENARTIFACT_RUNNER_RELAY_VOLUME" in readme or "_RELAY_VOLUME" in readme
    from openartifact.config import Settings

    assert (
        "relay_volume" not in Settings.model_fields
    )  # the compose file's own, like the tools volume


# ── the relay is switched on in the shipped deployment (ADR-184, increment 4) ──


def test_the_application_is_told_to_make_its_socket_in_the_volume_under_the_name_the_jobs_look_for() -> (
    None
):
    from openartifact.agents.external.adapter import RELAY_SOCKET

    environment = _compose()["services"]["openartifact"]["environment"]
    socket_path = environment["OPENARTIFACT_RELAY_SOCKET"]
    assert (
        str(Path(socket_path).parent) == SOCKET_DIRECTORY
    )  # the directory of the volume the application has read-write
    # the job finds the socket by the one name the adapter's order gives it: the file of the application and the file of the job are the same file
    assert Path(socket_path).name == Path(RELAY_SOCKET).name == "relay.sock"
    # the setting is read by the application; the runner has no use for it
    assert "OPENARTIFACT_RELAY_SOCKET" not in _compose()["services"]["runner"]["environment"]


def test_the_setting_is_the_one_the_application_reads_and_switches_the_relay_on() -> None:
    from openartifact.config import Settings

    assert Settings(relay_socket="").relay_socket == ""  # off by default: nothing is listened on
    on = Settings(
        relay_socket=_compose()["services"]["openartifact"]["environment"][
            "OPENARTIFACT_RELAY_SOCKET"
        ]
    )
    assert on.relay_socket == "/run/openartifact-relay/relay.sock"


def test_the_readme_and_the_configuration_guide_say_that_the_deployment_switches_the_relay_on() -> (
    None
):
    readme = (ROOT / "deploy" / "README.md").read_text(encoding="utf-8")
    assert "OPENARTIFACT_RELAY_SOCKET=/run/openartifact-relay/relay.sock" in readme
    assert "switches the relay on" in readme and "docker-compose.override.yml" in readme
    guide = (ROOT / "docs" / "guides" / "configuration.md").read_text(encoding="utf-8")
    assert "the compose file of the deployment sets it" in guide
    assert "refused before its job starts when the relay is off" in guide


# ── the configuration guide names every setting of the relay (ADR-184, increment 7) ──

GUIDE = ROOT / "docs" / "guides" / "configuration.md"
UNITS = {"MiB": 1024**2, "GiB": 1024**3}


def _guide_rows() -> dict[str, list[str]]:
    """The cells of every table row of the guide that starts with a variable of the relay (the runner's included): ``name -> [type, default, bounds, meaning]``."""
    rows: dict[str, list[str]] = {}
    for line in GUIDE.read_text(encoding="utf-8").splitlines():
        found = re.match(r"\| `(OPENARTIFACT_(?:RUNNER_)?RELAY_[A-Z_]+)` \| (.*) \|$", line)
        if found:
            rows[found.group(1)] = [cell.strip() for cell in found.group(2).split(" | ", 3)]
    return rows


def _number(text: str) -> int:
    """``1 MiB`` or ``64`` as a number of bytes or units."""
    amount, _, unit = text.strip().partition(" ")
    return int(amount) * UNITS.get(unit, 1)


def test_the_configuration_guide_has_a_row_for_every_relay_setting_with_its_default_and_its_bounds() -> (
    None
):
    from openartifact.config import Settings

    rows = _guide_rows()
    fields = {n: f for n, f in Settings.model_fields.items() if n.startswith("relay_")}
    assert len(fields) == 12  # the socket and the eleven limits: a new setting is a new row here
    assert {n for n in rows if not n.startswith("OPENARTIFACT_RUNNER_")} == {
        f"OPENARTIFACT_{n.upper()}" for n in fields
    }, "a row for a setting that is not there, or none for one that is"
    for name, field in fields.items():
        kind, default, bounds, meaning = rows[f"OPENARTIFACT_{name.upper()}"]
        assert meaning.endswith("."), name
        if name == "relay_socket":
            assert field.default == "" and default.startswith("*(empty: off)*"), default
            continue
        assert f"`{field.default}`" in default, (name, default)
        low = next((m.ge for m in field.metadata if hasattr(m, "ge")), None)
        high = next((m.le for m in field.metadata if hasattr(m, "le")), None)
        assert (low, high) != (None, None), name
        first, _, last = bounds.partition(" to ")
        assert (_number(first), _number(last)) == (low, high), (name, bounds)
        assert kind == "integer", name


def test_the_configuration_guide_describes_the_setting_of_the_runner_that_shows_the_volume_to_a_job() -> (
    None
):
    from openartifact.runtime.protocol import RELAY_MOUNT
    from openartifact.runtime.runner import RunnerSettings

    row = _guide_rows()["OPENARTIFACT_RUNNER_RELAY_VOLUME"]
    assert RunnerSettings.model_config.get("env_prefix") == "OPENARTIFACT_RUNNER_"
    assert "relay_volume" in RunnerSettings.model_fields
    assert RunnerSettings().relay_volume == "" and "empty: no job gets the relay" in row[1]
    meaning = row[3]
    assert f"`{RELAY_MOUNT}`" in meaning and "**read-only**" in meaning
    assert "OPENARTIFACT_RELAY_VOLUME" in meaning and DEFAULT_NAME in meaning
    # the compose file passes the name on, and a name that is a path is no volume name (the runner refuses it)
    environment = _compose()["services"]["runner"]["environment"]
    assert environment["OPENARTIFACT_RUNNER_RELAY_VOLUME"].startswith(
        "${OPENARTIFACT_RELAY_VOLUME:-"
    )
    for bad in ("/var/lib/volume", "name:rw", "a" * 64, "-lead"):
        with pytest.raises(ValueError, match="relay_volume"):
            RunnerSettings(relay_volume=bad)
