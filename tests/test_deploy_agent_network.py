"""The compose files around the network of agent jobs (ADR-116): what the shipped file keeps, and what an operator opts into.

The structure only; what a network does with the option is tested against Docker in ``tests/sandbox``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
BRIDGE_OPTION = "com.docker.network.bridge.name"
BRIDGE_EXAMPLE = DEPLOY / "docker-compose.agents-bridge.example.yml"
#: The longest name a Linux network interface can have.
INTERFACE_NAME_MAX = 15


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_the_shipped_file_gives_the_agents_network_no_bridge_name_so_existing_installations_keep_their_network() -> (
    None
):
    """A changed option makes compose remove the network and make it again (with a new address range, and not at all while a job is
    on it): the name of the bridge is the operator's opt-in, never the default."""
    options = _load(DEPLOY / "docker-compose.yml")["networks"]["agents"]["driver_opts"]
    assert options == {"com.docker.network.bridge.enable_icc": "false"}


def test_the_example_adds_a_bridge_name_to_the_agents_network_and_nothing_else() -> None:
    data = _load(BRIDGE_EXAMPLE)
    assert set(data) == {"networks"}, (
        "an example that adds a service or a volume is not only a name"
    )
    assert set(data["networks"]) == {"agents"}
    network = data["networks"]["agents"]
    assert set(network) == {"driver_opts"}, "the name and the driver of the network stay the file's"
    assert set(network["driver_opts"]) == {BRIDGE_OPTION}


def _default_bridge_name() -> str:
    """The name the example gives when the operator sets nothing: ``${VARIABLE:-name}``."""
    text = str(_load(BRIDGE_EXAMPLE)["networks"]["agents"]["driver_opts"][BRIDGE_OPTION])
    found = re.fullmatch(r"\$\{OPENARTIFACT_AGENT_BRIDGE:-([a-z][a-z0-9-]*)\}", text)
    assert found, f"the name is not ${{OPENARTIFACT_AGENT_BRIDGE:-name}}: {text}"
    return found.group(1)


def test_the_default_bridge_name_fits_a_linux_interface_name() -> None:
    name = _default_bridge_name()
    assert 0 < len(name) <= INTERFACE_NAME_MAX, name


def test_the_guide_shows_host_rules_for_the_bridge_the_example_names() -> None:
    guide = (ROOT / "docs" / "guides" / "security.md").read_text(encoding="utf-8")
    name = _default_bridge_name()
    rules = re.findall(r"^iptables .*$", guide, flags=re.M)
    assert rules, "the guide shows no rule"
    assert all(f"-i {name}" in rule for rule in rules), rules
    chains = {m.group(1) for rule in rules if (m := re.search(r"-[IA] (\S+)", rule))}
    assert {"INPUT", "DOCKER-USER"} <= chains, chains
