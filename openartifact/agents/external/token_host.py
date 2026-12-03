"""The one host a git token may be sent to (ADR-116, addendum 3).

The git token of an agent run is a GitHub credential (type ``github_pat``). The credential names the GitHub **server** its token belongs to
(its field ``base_url``: empty or ``https://api.github.com`` for github.com, ``https://HOST/api/v3`` for a GitHub Enterprise server). A card
field can name any repository address, and it can be changed by everyone who edits the board; so the address of a run must never decide
where the token goes. The token is used only when the repository's host is the host of that server; for any other host the clone runs
without it. The same host is handed to the job (``token_host`` of its order) and checked a second time by the askpass helper of the image
for every host git asks a password of, so a redirect to another host does not get the token either.
"""

from __future__ import annotations

from urllib.parse import urlsplit

#: The API address of github.com and the host its repositories are on.
GITHUB_API_HOST = "api.github.com"
GITHUB_HOST = "github.com"
HTTPS_PORT = 443


def _normal(host: str | None, port: int | None) -> str:
    """``host`` in lower case, with the port when it is not the default one of https; ``""`` for no host."""
    if not host:
        return ""
    host = host.lower().rstrip(".")
    return host if port in (None, HTTPS_PORT) else f"{host}:{port}"


def _split(address: str) -> tuple[str | None, int | None]:
    try:
        parts = urlsplit(address.strip())
        return parts.hostname, parts.port
    except ValueError:  # a port that is not a number
        return None, None


def server_host(server: str) -> str:
    """The host the git token of a credential belongs to: the host of the web address of the server named by ``server`` (the credential's
    ``base_url``). Empty: github.com. ``api.github.com``: github.com. ``api.NAME.ghe.com`` (GitHub with data residency): ``NAME.ghe.com``.
    Anything else (GitHub Enterprise Server, ``https://HOST/api/v3``): its own host. ``""`` when the address has no usable host: then no
    host matches and the token is never used."""
    if not server.strip():
        return GITHUB_HOST
    host, port = _split(server)
    if host is None:
        return ""
    low = host.lower().rstrip(".")
    if low == GITHUB_API_HOST and port in (None, HTTPS_PORT):
        return GITHUB_HOST
    if low.startswith("api.") and low.endswith(".ghe.com") and port in (None, HTTPS_PORT):
        return low[len("api.") :]
    return _normal(host, port)


def repository_host(url: str) -> str:
    """The host of a repository address (``""`` when it has none)."""
    host, port = _split(url)
    return _normal(host, port)


def allows(url: str, server: str) -> bool:
    """Whether the token of the credential whose server is ``server`` may be sent to the host of the repository ``url``."""
    wanted = server_host(server)
    return bool(wanted) and repository_host(url) == wanted


def withheld_message(server: str) -> str:
    """What a run says when the token is not used for its repository's host."""
    shown = server_host(server) or "no usable host"
    return f"No git token for this address: the token is only used for {shown}"
