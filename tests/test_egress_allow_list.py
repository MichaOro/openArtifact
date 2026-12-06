"""The list of hosts agent jobs may reach (``deploy/egress/entrypoint.sh``, compose profile ``egress``): the script turns the operator's
list into the configuration of the proxy, and refuses a line it cannot be sure of before the proxy starts. The proxy itself, and what
it lets through, is tested against Docker in ``tests/sandbox/test_egress.py``."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "egress" / "entrypoint.sh"
SHIPPED_LIST = ROOT / "deploy" / "egress" / "allow.txt"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="the script needs a POSIX sh")


def _build(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Run the script with a stand-in for Squid that only reports how it was started."""
    (tmp_path / "allow.txt").write_text(text, encoding="utf-8")
    return subprocess.run(
        ["sh", str(SCRIPT)],
        env={
            "PATH": "/usr/bin:/bin",
            "EGRESS_ALLOW_FILE": str(tmp_path / "allow.txt"),
            "EGRESS_CONF": str(tmp_path / "squid.conf"),
            "EGRESS_SQUID": "echo",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _config(tmp_path: Path) -> list[str]:
    return (tmp_path / "squid.conf").read_text(encoding="utf-8").splitlines()


def test_a_name_is_allowed_on_port_443_only_and_a_comment_or_a_blank_line_is_nothing(
    tmp_path: Path,
) -> None:
    done = _build(tmp_path, "# the git host\ngithub.com   # and why\n\n\t.example.org\r\n")
    assert done.returncode == 0, done.stderr
    config = _config(tmp_path)
    assert "acl listed dstdomain .invalid github.com .example.org" in config
    assert "http_access allow CONNECT tls_port listed" in config
    assert not [line for line in config if line.startswith("http_access allow entry_")]


def test_a_name_with_a_port_is_allowed_for_that_port_before_the_private_addresses_are_refused(
    tmp_path: Path,
) -> None:
    """The one way to a model server on the Docker host, which is a private address: it comes before the rule that refuses those."""
    done = _build(
        tmp_path, "github.com\n# the model server of the host\nhost.docker.internal:4000\n"
    )
    assert done.returncode == 0, done.stderr
    config = _config(tmp_path)
    assert "acl entry_3_host dstdomain host.docker.internal" in config
    assert "acl entry_3_port port 4000" in config
    allowed = config.index("http_access allow entry_3_host entry_3_port")
    assert allowed < config.index("http_access deny private_dst")
    assert config.index("http_access deny private_dst") < config.index(
        "http_access allow CONNECT tls_port listed"
    )  # a name without a port never reaches a private address
    assert "host.docker.internal" not in next(
        line for line in config if line.startswith("acl listed ")
    )  # and it is not also allowed on 443


def test_the_proxy_starts_in_the_foreground_with_the_configuration_the_script_wrote(
    tmp_path: Path,
) -> None:
    done = _build(tmp_path, "github.com\n")
    assert done.stdout.strip() == f"-NYC -f {tmp_path / 'squid.conf'}"


def test_an_empty_list_allows_nothing_and_the_proxy_still_starts(tmp_path: Path) -> None:
    done = _build(tmp_path, "# nothing yet\n")
    assert done.returncode == 0, done.stderr
    config = _config(tmp_path)
    assert "acl listed dstdomain .invalid" in config and config[-1] == "http_access deny all"


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("10.0.0.5", "is an IP address"),
        ("10.0.0.5:4000", "is an IP address"),
        ("two words", "one host or host:port per line"),
        ("x:0", "no usable port"),
        ("x:65536", "no usable port"),
        ("x:123456", "no usable port"),
        ("x:", "no usable port"),
        ("a:1:2", "no usable port"),
        (":80", "not a host name"),
        ("a..b", "not a host name"),
        ("-x", "not a host name"),
        ("x.-y", "not a host name"),
        ("bad!", "not a host name"),
        ("*.example.com", "not a host name"),
        ("https://github.com", "not a host name"),
        ("github.com/path", "not a host name"),
    ],
)
def test_a_line_that_is_not_a_name_or_a_name_and_a_port_stops_the_start_and_says_which_line(
    tmp_path: Path, line: str, reason: str
) -> None:
    done = _build(tmp_path, f"github.com\n{line}\n")
    assert done.returncode == 1, done.stdout
    assert "line 2: " in done.stderr and reason in done.stderr, done.stderr
    assert done.stdout == ""  # the proxy was not started


def test_a_list_that_cannot_be_read_stops_the_start(tmp_path: Path) -> None:
    done = subprocess.run(
        ["sh", str(SCRIPT)],
        env={
            "PATH": "/usr/bin:/bin",
            "EGRESS_ALLOW_FILE": str(tmp_path / "missing.txt"),
            "EGRESS_CONF": str(tmp_path / "c"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1 and "cannot be read" in done.stderr


def test_the_shipped_list_is_accepted_and_names_what_the_install_of_both_clis_needs(
    tmp_path: Path,
) -> None:
    done = _build(tmp_path, SHIPPED_LIST.read_text(encoding="utf-8"))
    assert done.returncode == 0, done.stderr
    (listed,) = [line for line in _config(tmp_path) if line.startswith("acl listed ")]
    for name in ("github.com", "downloads.claude.ai", "release-assets.githubusercontent.com"):
        assert name in listed.split()
    assert not [
        line for line in _config(tmp_path) if line.startswith("http_access allow entry_")
    ], (
        "a model server on the host is an entry the operator adds, not one that is open from the start"
    )
