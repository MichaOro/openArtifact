"""Application configuration.

All settings are externalized via environment variables with the
OPENARTIFACT_ prefix. No secrets or hardcoded paths are embedded.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET_KEY = "change-me-in-production"
MIN_TOKEN_LENGTH = 32
MIN_SECRET_KEY_LENGTH = 32
#: Distinct characters below which a token or secret key is reported as weak at start (``openssl rand -hex 32`` has 14 or more).
MIN_DISTINCT_CHARACTERS = 8
#: The host names open mode answers to when no ``allowed_hosts`` are set: a page of another site that rebinds its own name to
#: this machine sends its own name as ``Host`` and is refused (DNS rebinding, SA-04).
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    Configuration groups: server (host, port, debug), database (data directory and file name),
    security (secret key, API token, hosts, cookie, limits), engine limits and logging.
    """

    model_config = SettingsConfigDict(
        env_prefix="OPENARTIFACT_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Server ──────────────────────────────────────────────────────

    # Loopback by default (ADR-101): a start by hand is reachable from this machine only. The image sets OPENARTIFACT_HOST=0.0.0.0 itself,
    # because inside the container the application must listen on every address for the published port to arrive.
    host: str = "127.0.0.1"
    port: int = Field(default=2909, ge=1, le=65535)
    debug: bool = False

    # ── Database ────────────────────────────────────────────────────
    # Database path is composed from data_dir + database_filename
    # to keep the location configurable and external to source.
    data_dir: Path = Path("/data")
    database_filename: str = "openartifact.db"

    # ── Security ────────────────────────────────────────────────────
    #: Signs the session cookie and, through a derived key, encrypts the stored credentials. At least 32
    #: characters as soon as a token is set (``python -c "import secrets; print(secrets.token_hex(32))"``).
    secret_key: str = DEFAULT_SECRET_KEY
    #: Secret keys before the current one, comma separated, newest first (SA-07): stored credentials written with one of them stay
    #: readable until ``openartifact rekey`` has written them again with ``secret_key``. Cookies and sessions use the current key.
    secret_keys_previous: str = ""
    #: The one access token (at least 32 characters): the whole application asks for it, as a bearer
    #: header or through the sign-in page. Empty: the pages and the browser API are open, and the
    #: integration API (``/api/v1``) and the MCP server (``/mcp``) refuse everything (401).
    api_token: str = ""
    #: Host names the application answers to, comma separated (``example.com, *.example.org``); a
    #: ``Host`` header outside the list is refused (protects against DNS rebinding). Empty: with a token every host is accepted
    #: (the token protects); without a token (open mode) only ``localhost``, ``127.0.0.1`` and ``[::1]``.
    allowed_hosts: str = ""
    #: Lets the application start without an ``api_token`` although it does not listen on loopback (``host`` is ``0.0.0.0``, ``::`` or an
    #: address of the network, as in the image): everyone who can reach the port can then use it. Off by default: such a start is
    #: refused and the message names this switch and the token. A start on loopback without a token needs no switch.
    allow_open_network: bool = False
    #: Whether the session cookie is ``Secure`` (and named ``__Host-oa_session``): ``auto`` follows the
    #: request scheme, ``true`` is right behind a TLS-terminating proxy.
    cookie_secure: Literal["auto", "true", "false"] = "auto"
    #: Whether the session cookie outlives the browser. Off (default): it is a session cookie, without ``Max-Age`` and ``Expires``, and
    #: a closed browser is signed out (ADR-194, 5.5). On: it lasts as long as the session does (``session_max_days``). The limits kept
    #: on the server (``session_max_days``, ``session_idle_minutes``) apply in both modes.
    session_cookie_persistent: bool = False
    #: Where a sign-out of a single-sign-on session sends the browser when the provider's discovery document names no
    #: ``end_session_endpoint`` (an absolute http(s) address; empty: the sign-out stays local and the sign-in page says so).
    sso_logout_url: str = ""
    #: Single sign-in through OpenID Connect (ADR-043), next to the API token: the address of the
    #: provider (Authelia, Keycloak, ...; its ``/.well-known/openid-configuration`` is read), the client
    #: the provider knows this application as, and the client secret. All three or none.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    #: Who may come in, comma separated, each matched against the ID token (or userinfo): e-mail
    #: addresses (verified ones only), user names (``preferred_username`` or ``sub``) and groups. One
    #: match is enough; with none set SSO is refused at start, because everyone who is in may do everything.
    oidc_allowed_emails: str = ""
    oidc_allowed_users: str = ""
    oidc_allowed_groups: str = ""
    #: What the sign-in asks the provider for (``groups`` is what Authelia calls its groups claim).
    oidc_scopes: str = "openid profile email groups"
    #: The text of the button on the sign-in page.
    oidc_button_label: str = "Sign in with SSO"
    #: The public address of this application (``https://oa.example.org``) when the redirect address
    #: cannot be taken from the request; empty: the request's own.
    public_url: str = ""
    #: The longest a browser session lasts (days) and how long it may stay unused (minutes; 0: no idle limit). A session is
    #: kept on the server (WP-05): a sign-out ends it, the operator can end any one (``/api/sessions``).
    session_max_days: int = Field(default=30, ge=1, le=365)
    session_idle_minutes: int = Field(default=7 * 24 * 60, ge=0, le=365 * 24 * 60)
    #: How long a security event is kept (days, WP-06); the log line on stdout is the copy for a collector outside.
    security_events_keep_days: int = Field(default=365, ge=1, le=3650)
    #: SSO: match ``OPENARTIFACT_OIDC_ALLOWED_USERS`` against the subject (``sub``) only, not the user name. Some providers let a
    #: person change their own ``preferred_username`` (SA-17); the subject is stable.
    oidc_users_by_subject_only: bool = False
    #: How long the old token of an internal credential still works after a rotation (seconds); a rotation may
    #: name another time (0: it ends at once). ADR-051.
    credentials_rotation_grace_seconds: int = Field(default=3600, ge=0, le=30 * 24 * 3600)
    #: Largest request body in bytes; a larger one gets ``413``. 8 MiB hold ten content texts of 100,000 characters of the widest UTF-8 (4 bytes each, 4 MB) and
    #: the JSON around them, twice over (ADR-142, second pass; it was 1 MiB, which held two).
    max_request_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=1024**3)
    #: Largest size of the inputs one action or pipeline gets together (JSON in UTF-8, ``engine/context.py`` ``INPUTS_LIMIT_BYTES``); more fails the call
    #: before it starts. 8 MiB hold twenty texts of 100,000 characters of 4 bytes each. The inputs stay in memory for as long as the run does.
    run_inputs_max_bytes: int = Field(default=8 * 1024 * 1024, ge=64 * 1024, le=256 * 1024 * 1024)
    #: Opt-out only: adds ``'unsafe-inline'`` to the script policy. The pages have no inline scripts, so
    #: the default policy is ``script-src 'self'``.
    csp_script_unsafe_inline: bool = False
    #: Whether the interactive API page (``/api/docs``, Swagger UI) is served. It loads its scripts from a public CDN, the only
    #: external asset of the application; off, the page does not exist and no policy names the CDN. The OpenAPI document stays.
    docs_enabled: bool = True

    # ── Engine limits ───────────────────────────────────────────────
    #: Runs that may be active at the same time; a further start is refused with ``429``.
    max_concurrent_runs: int = Field(default=8, ge=1, le=1024)
    #: Open event streams (browser tabs); a further one gets ``503``.
    max_sse_subscribers: int = Field(default=50, ge=1, le=100000)

    # ── Guards (ADR-060) ────────────────────────────────────────────
    #: The shortest interval an interval guard may check at, in seconds; a guard that asks for less is refused
    #: (``422``) and a stored one is checked at this interval at least.
    guard_min_interval_seconds: float = Field(default=30, ge=0.1, le=86400)
    #: Firings of one guard on one scope in one run; the next firing is skipped and the cap is recorded once.
    guard_max_firings: int = Field(default=20, ge=1, le=10000)
    #: How long a guard (its condition and its own action) may take; then the flow goes on (fail open).
    guard_timeout_seconds: float = Field(default=600, ge=0.1, le=86400)
    #: The shortest spacing of two heartbeats of one execution, in seconds; a closer one gets ``429``.
    heartbeat_min_spacing_seconds: float = Field(default=1.0, ge=0, le=3600)

    # ── Execution history ───────────────────────────────────────────
    #: How many executions of an artifact are kept when its owner has set no retention policy of its
    #: own; the oldest finished ones beyond that are deleted. ``0`` keeps all of them: the database then
    #: grows with every run (outputs of up to 1 MiB each), so use it only with a policy per artifact.
    execution_history_default_keep: int = Field(default=50, ge=0, le=100000)

    # ── Card rules ──────────────────────────────────────────────────
    #: How often the card rules archive and delete cards (seconds; also when the rules are saved). ``0``: only then.
    card_sweep_interval_seconds: float = Field(default=900, ge=0, le=86400)

    # ── Code and HTTP nodes ─────────────────────────────────────────
    #: Whether Execute Command nodes (kind ``code``: shell or Python text) and the Execute Command Tool of agents run.
    #: They run in a container per job through the runner (``code_runtime``, ADR-113); the default stays OFF
    #: (ADR-075): a node then fails with a message that names this switch. Switch on with ``OPENARTIFACT_CODE_NODES_ENABLED=true``.
    code_nodes_enabled: bool = False
    #: Whether Code nodes (kind ``script``: Python without commands, ADR-118) run. On by default, unlike Execute Command: a Code node runs
    #: only in the sandbox (``code_runtime`` must be ``sandbox`` and the runner must be reachable), with no network, no application data and
    #: no secrets, so it needs no extra consent; without the runner it fails with a message. ``OPENARTIFACT_CODE_SCRIPTS_ENABLED=false`` forbids it.
    code_scripts_enabled: bool = True
    #: Execute Command nodes in *open mode* (no ``api_token``). Off by default: without a token everyone who reaches
    #: the port can create and run one, i.e. run commands as the application's user, so they
    #: then fail with an explanation. Switch on only for local development on a trusted machine.
    code_nodes_without_token: bool = False
    #: Largest stdout and stderr (each, in bytes) kept of an Execute Command node; the rest is cut off. A node may set a lower
    #: limit of its own (ADR-075); this one is the ceiling.
    code_output_limit_bytes: int = Field(default=65536, ge=1024, le=64 * 1024 * 1024)
    #: Largest response body (bytes) an HTTP node reads; the rest is cut off.
    http_response_limit_bytes: int = Field(default=1024 * 1024, ge=1024, le=1024**3)
    #: Whether HTTP nodes may call loopback, private, link-local and metadata addresses. Off by
    #: default (protects the host network); self-hosters calling their own services switch it on.
    http_allow_private_networks: bool = False
    #: For the tests of the handbook sync only (card #283): scheme and host the archive is fetched from instead of ``https://codeload.github.com``
    #: (a fake server on this machine; it also lets that one request reach a loopback address). Never set in a deployment; the user and the
    #: assistant cannot set it, only the process's environment.
    handbook_test_base: str | None = None
    #: For the tests of the reading GitHub tools of the assistant only (card #290): scheme and host the requests go to instead of
    #: ``https://api.github.com`` (a fake server on this machine; it also lets those requests reach a loopback address). Never set in a deployment.
    assistant_github_test_base: str | None = None
    #: Whether the tools of an agent (MCP Client, Postgres Tool) may be on a
    #: loopback, private or link-local address; a tool must also have its own switch on. An LLM provider
    #: needs none of this (ADR-042). It does not open HTTP nodes (``http_allow_private_networks``
    #: does), and cloud metadata addresses stay refused.
    llm_allow_private_networks: bool = False

    #: Address space (virtual memory) of a Code node's process in MiB (``RLIMIT_AS``). Python and the
    #: shell need little; runtimes that reserve much address space (Java, Node.js, Go) need more.
    code_memory_limit_mb: int = Field(default=512, ge=64, le=65536)
    #: Processes and threads a Code node may add (``RLIMIT_NPROC``). The kernel counts per user, not
    #: per process tree, so the limit is the user's current count plus this number. Does not apply
    #: to a process that runs as root.
    code_process_limit: int = Field(default=64, ge=1, le=4096)
    #: Largest file in MiB a Code node's process may write (``RLIMIT_FSIZE``).
    code_file_size_limit_mb: int = Field(default=64, ge=1, le=10240)
    #: Open files of a Code node's process (``RLIMIT_NOFILE``).
    code_open_files_limit: int = Field(default=256, ge=16, le=65536)
    #: Where Execute Command runs (ADR-113). ``sandbox``: every job in a container of its own, through the runner
    #: (``OPENARTIFACT_CODE_RUNNER_SOCKET``); without a runner the node fails, it never falls back. ``unsandboxed``: as a child of
    #: the application with its rights, for development and tests only (the start warns).
    code_runtime: Literal["sandbox", "unsandboxed"] = "sandbox"
    #: The runner's socket (the volume the application shares with the runner in compose).
    code_runner_socket: Path = Path("/run/openartifact-runner/runner.sock")
    #: Whether an Execute Command node may ask for network access at all; the runner must offer a network too
    #: (``OPENARTIFACT_RUNNER_NETWORK``). Off: no job has a network interface.
    code_network_allowed: bool = False
    #: CPUs a job may use (a cgroup limit of its container; the sandbox only).
    code_cpu_limit: float = Field(default=1.0, gt=0, le=64)

    # ── Files of an execution (ADR-119) ─────────────────────────────
    #: The limits of the text files a Code node returns and keeps for the later nodes of its execution: files in one result, bytes of one
    #: file, bytes of all files of one node, bytes of all files of one execution, and the bytes of the input files one Code node may
    #: open (the request to the runner is bounded to 4 MiB, so this one cannot be raised above 2 MiB).
    run_files_max_count: int = Field(default=50, ge=1, le=200)
    run_files_max_file_bytes: int = Field(default=1024 * 1024, ge=1024, le=4 * 1024 * 1024)
    run_files_max_node_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=16 * 1024 * 1024)
    run_files_max_execution_bytes: int = Field(
        default=50 * 1024 * 1024, ge=1024, le=1024 * 1024 * 1024
    )
    script_input_max_bytes: int = Field(default=2 * 1024 * 1024, ge=1024, le=2 * 1024 * 1024)

    # ── External coding agents (ADR-116) ────────────────────────────
    #: Whether a job of an external coding agent (and the install job of its CLI) may ask for network access: the model server and
    #: the CLI's download need it. A switch of its own, separate from ``code_network_allowed``; the runner must offer the agent
    #: network too (``OPENARTIFACT_RUNNER_AGENT_NETWORK``). Off: the commands of ``openartifact external`` say so and do nothing.
    external_agents_network_allowed: bool = False
    #: Branch names that no node moves or deletes, whatever a pipeline says, comma separated (``release, staging``; names, not patterns). The default
    #: branch of a repository is always protected and need not be listed. The *Branch* writes of the GitHub node read it (ADR-104, update of
    #: 2026-12-13; ADR-183 section 10); it is a setting of the instance and not of a node, so that whoever edits a pipeline cannot lift it.
    external_agents_protected_branches: str = ""
    #: The version of Claude Code that ``openartifact external install claude-code`` installs: a fixed version, never a channel.
    external_claude_code_version: str = Field(
        default="2.1.326", pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$"
    )
    #: The version of OpenCode that ``openartifact external install opencode`` installs: a fixed version the installer has pinned.
    external_opencode_version: str = Field(
        default="1.19.6", pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$"
    )

    # ── Relay of model calls (ADR-184) ──────────────────────────────
    #: The Unix socket the relay serves on: a coding agent's job reaches its model through it, with the provider's key kept in the
    #: application. Empty (the default): there is no relay and nothing is listened on. The socket file is made when the application starts
    #: (a stale one is replaced), may be used by any user, and is removed when it stops; its directory must exist.
    relay_socket: str = ""
    #: Largest request body the relay takes (``413`` above): the size of the runner's request (ADR-178).
    relay_max_request_bytes: int = Field(
        default=32 * 1024 * 1024, ge=1024 * 1024, le=256 * 1024 * 1024
    )
    #: Requests in flight for one run's token and for the relay as a whole (``429`` with ``retry-after`` above).
    relay_in_flight_per_token: int = Field(default=4, ge=1, le=64)
    relay_in_flight_total: int = Field(default=16, ge=1, le=256)
    #: Requests a token may make in a minute (``429``) and in all (``403``: the run has used its requests).
    relay_requests_per_minute: int = Field(default=120, ge=1, le=100_000)
    relay_requests_per_run: int = Field(default=5000, ge=1, le=10_000_000)
    #: Bytes of answers one run may receive; a stream that goes beyond is ended (the CLI sees a dropped connection).
    relay_response_bytes_per_run: int = Field(
        default=256 * 1024 * 1024, ge=1024 * 1024, le=64 * 1024**3
    )
    #: The longest silence of the provider (or of the CLI while it sends its body) between two chunks, in seconds; a stream's pings count.
    relay_idle_seconds: int = Field(default=120, ge=1, le=3600)
    #: How long the relay waits to resolve the provider's host and connect to it, in seconds.
    relay_connect_seconds: int = Field(default=10, ge=1, le=120)
    #: A token that is refused this many times (an unknown path, a wrong interface or model, a body that is too large) is revoked.
    relay_max_refusals: int = Field(default=20, ge=1, le=1000)
    #: Requests with a token the relay does not know that it still answers in a minute, for the relay as a whole (``429`` above).
    relay_unknown_tokens_per_minute: int = Field(default=120, ge=1, le=100_000)
    #: Seconds a run's token lives beyond the job's time limit (read where the token is opened).
    relay_deadline_grace_seconds: int = Field(default=120, ge=0, le=3600)

    # ── Logging ─────────────────────────────────────────────────────
    #: Python log level name, case-insensitive (``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``, ``CRITICAL``).
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    #: Path of a layout file (YAML or JSON): per slot id of the core registry an ordered list of keys that come first (ADR-131).
    #: Empty: no layout, the order is ``(number, distribution, key)``. The file is the installation's, not a distribution's.
    layout: str = ""

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @property
    def allowed_host_list(self) -> list[str]:
        """The ``allowed_hosts`` setting as a list of lower-case patterns."""
        return [h.strip().lower() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def external_agents_protected_branch_list(self) -> tuple[str, ...]:
        """The ``external_agents_protected_branches`` setting as a tuple of names (trimmed, no empty entry)."""
        return tuple(self._names(self.external_agents_protected_branches))

    @property
    def secret_key_ring(self) -> list[str]:
        """The keys that open stored credentials: the current one first, then the previous ones."""
        return [
            self.secret_key,
            *[k.strip() for k in self.secret_keys_previous.split(",") if k.strip()],
        ]

    @property
    def effective_host_list(self) -> list[str]:
        """The host names the Host check accepts: the configured list; without one, every host while a token protects the
        application, and only the loopback names in open mode (SA-04: nothing but the token or the Host check stops a page that
        rebinds its own name to this machine)."""
        if self.allowed_host_list:
            return self.allowed_host_list
        return [] if self.api_token else list(LOOPBACK_HOSTS)

    def security_warnings(self) -> list[str]:
        """What is allowed but weak: said at start, never refused (a refusal would end running deployments)."""
        warnings: list[str] = []
        for name, value in (
            ("OPENARTIFACT_API_TOKEN", self.api_token),
            ("OPENARTIFACT_SECRET_KEY", self.secret_key if self.api_token else ""),
        ):
            if value and len(set(value)) < MIN_DISTINCT_CHARACTERS:
                warnings.append(
                    f"{name} has fewer than {MIN_DISTINCT_CHARACTERS} different characters: make a random one "
                    "(openssl rand -hex 32)"
                )
        if self.api_token and not self.allowed_host_list:
            warnings.append(
                "OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application "
                "is reached by"
            )
        return warnings

    @property
    def oidc_enabled(self) -> bool:
        """Whether SSO is configured (issuer, client id and secret)."""
        return bool(self.oidc_issuer and self.oidc_client_id and self.oidc_client_secret)

    @staticmethod
    def _names(value: str) -> list[str]:
        return [v.strip() for v in value.split(",") if v.strip()]

    @property
    def oidc_allowed(self) -> tuple[list[str], list[str], list[str]]:
        """The lists of who may come in: lower-case e-mail addresses, user names, groups."""
        return (
            [e.lower() for e in self._names(self.oidc_allowed_emails)],
            self._names(self.oidc_allowed_users),
            self._names(self.oidc_allowed_groups),
        )

    @property
    def listens_on_loopback(self) -> bool:
        """Whether ``host`` is an address only this machine can reach: ``localhost`` or a loopback address (any ``127.x``, ``::1``).
        ``0.0.0.0``, ``::``, another address and any other name are not."""
        name = self.host.strip().removeprefix("[").removesuffix("]").lower()
        if name == "localhost":
            return True
        try:
            address = ipaddress.ip_address(name)
        except ValueError:
            return False
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return address.is_loopback

    def open_network_problem(self) -> str | None:
        """The sentence that says why the application will not start open to the network, or ``None``: no token, a bind off loopback and
        no explicit switch. A start on loopback without a token is not a problem (a warning at most, ``lifecycle.start_warnings``)."""
        if self.api_token or self.allow_open_network or self.listens_on_loopback:
            return None
        return (
            f"The application would listen on {self.host!r} (OPENARTIFACT_HOST), not on this machine only, and no access token is set, so "
            f"everyone who can reach port {self.port} could use it. Set OPENARTIFACT_API_TOKEN (and OPENARTIFACT_SECRET_KEY; for example "
            "openssl rand -hex 32), or, if open access on that network is what you want, set OPENARTIFACT_ALLOW_OPEN_NETWORK=true"
        )

    def security_problems(self) -> list[str]:
        """What makes the security settings unusable (the application refuses to start with these)."""
        problems: list[str] = []
        if message := self.open_network_problem():
            problems.append(message)
        if self.api_token:
            if len(self.api_token) < MIN_TOKEN_LENGTH:
                problems.append(
                    f"OPENARTIFACT_API_TOKEN must have at least {MIN_TOKEN_LENGTH} characters "
                    "(for example: openssl rand -hex 32)"
                )
            if not self.secret_key or self.secret_key == DEFAULT_SECRET_KEY:
                problems.append(
                    "OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token "
                    "is used (it signs the session cookie)"
                )
            elif len(self.secret_key) < MIN_SECRET_KEY_LENGTH:
                problems.append(
                    f"OPENARTIFACT_SECRET_KEY must have at least {MIN_SECRET_KEY_LENGTH} characters "
                    "when an API token is used (it signs the session cookie and encrypts stored "
                    'credentials; for example: python -c "import secrets; print(secrets.token_hex(32))")'
                )
        configured = {
            "OPENARTIFACT_OIDC_ISSUER": self.oidc_issuer,
            "OPENARTIFACT_OIDC_CLIENT_ID": self.oidc_client_id,
            "OPENARTIFACT_OIDC_CLIENT_SECRET": self.oidc_client_secret,
        }
        if any(configured.values()):
            problems.extend(
                f"{name} is missing: single sign-on needs the issuer, the client id and the client secret"
                for name, value in configured.items()
                if not value
            )
            if not self.api_token:
                problems.append(
                    "OIDC single sign-on needs OPENARTIFACT_API_TOKEN: the token is what closes the "
                    "application, the sign-in opens it again"
                )
            if not any(self.oidc_allowed):
                problems.append(
                    "OPENARTIFACT_OIDC_ALLOWED_EMAILS, OPENARTIFACT_OIDC_ALLOWED_USERS or "
                    "OPENARTIFACT_OIDC_ALLOWED_GROUPS must name who may sign in with SSO "
                    "(everyone who gets in may do everything)"
                )
        return problems

    @property
    def database_url(self) -> str:
        """The async SQLAlchemy URL of the SQLite file (``data_dir`` / ``database_filename``).

        WAL mode is not part of the URL; the engine switches it on per connection (see ``database.py``).
        """
        return f"sqlite+aiosqlite:///{self.data_dir / self.database_filename}"

    @property
    def is_production(self) -> bool:
        """Whether this is a production run (anything but debug mode)."""
        return not self.debug


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings.

    Uses lru_cache to avoid reloading settings on every call.
    Settings are loaded from environment variables with OPENARTIFACT_ prefix
    and fallback .env file.
    """
    return Settings()
