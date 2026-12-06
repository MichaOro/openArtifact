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


# ── the egress profile ────────────────────────────────────────────────

COMPOSE = DEPLOY / "docker-compose.yml"


def _compose() -> dict[str, Any]:
    return _load(COMPOSE)


def test_the_proxy_is_a_service_of_the_profile_only_so_a_plain_up_does_not_start_it() -> None:
    services = _compose()["services"]
    assert services["egress-proxy"]["profiles"] == ["egress"]
    assert [name for name, s in services.items() if "profiles" not in s] == [
        "openartifact",
        "agent-image",
        "runner",
    ]


def test_the_internal_network_is_used_by_the_proxy_alone_and_the_proxy_has_no_other_network() -> (
    None
):
    """No job is in the proxy's way out, and nothing but the proxy is in the network the jobs would join with the profile: the
    application, the runner and the agent-image service keep what they have."""
    data = _compose()
    users = {
        name: set(service.get("networks", ["default"]))
        for name, service in data["services"].items()
    }
    assert users["egress-proxy"] == {"agents-egress", "egress-out"}
    assert [n for n, nets in users.items() if nets & {"agents-egress", "egress-out"}] == [
        "egress-proxy"
    ]
    network = data["networks"]["agents-egress"]
    assert network["internal"] is True
    assert network["driver_opts"] == {
        "com.docker.network.bridge.gateway_mode_ipv4": "isolated",
        "com.docker.network.bridge.enable_icc": "true",
    }
    assert "internal" not in data["networks"]["egress-out"]  # the one network with a way out


def test_the_proxy_is_hardened_like_the_runner_and_publishes_nothing_and_reads_only_its_two_files() -> (
    None
):
    proxy = _compose()["services"]["egress-proxy"]
    assert proxy["read_only"] is True and proxy["cap_drop"] == ["ALL"]
    assert proxy["security_opt"] == ["no-new-privileges:true"]
    assert "ports" not in proxy and "env_file" not in proxy and "user" not in proxy
    assert all(volume.endswith(":ro") for volume in proxy["volumes"]) and len(proxy["volumes"]) == 2
    assert proxy["mem_limit"] and proxy["pids_limit"]
    # the host is reached through its own name and nowhere else
    assert proxy["extra_hosts"] == ["host.docker.internal:host-gateway"]


def test_the_image_of_the_proxy_is_pinned_by_digest() -> None:
    image = _compose()["services"]["egress-proxy"]["image"]
    assert re.search(r"@sha256:[0-9a-f]{64}\}$", image), image


def test_the_runner_gets_no_proxy_unless_the_operator_sets_one() -> None:
    environment = _compose()["services"]["runner"]["environment"]
    assert environment["OPENARTIFACT_RUNNER_AGENT_PROXY"] == "${OPENARTIFACT_AGENT_PROXY:-}"
    # the network of agent jobs is the old one by default
    assert environment["OPENARTIFACT_RUNNER_AGENT_NETWORK"] == (
        "${OPENARTIFACT_AGENT_NETWORK:-openartifact-agents}"
    )


def test_the_names_the_guides_and_the_example_settings_use_are_the_ones_of_the_file() -> None:
    compose = _compose()
    default = re.search(
        r"\$\{OPENARTIFACT_EGRESS_NETWORK:-([a-z-]+)\}",
        compose["networks"]["agents-egress"]["name"],
    )
    assert default
    example = (DEPLOY / ".env.example").read_text(encoding="utf-8")
    assert f"OPENARTIFACT_AGENT_NETWORK={default.group(1)}" in example
    port = re.search(
        r"^http_port (\d+)$", (DEPLOY / "egress" / "entrypoint.sh").read_text(), flags=re.M
    )
    assert port and f"OPENARTIFACT_AGENT_PROXY=http://egress-proxy:{port.group(1)}" in example
    assert "COMPOSE_PROFILES=egress" in example
