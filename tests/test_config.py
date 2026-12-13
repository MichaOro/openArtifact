"""Tests for application configuration."""

from __future__ import annotations

import pytest

from openartifact.config import Settings
from tests.helpers import bare_settings


def test_settings_defaults() -> None:
    """Settings use documented defaults."""
    s = bare_settings()
    assert (
        s.host == "127.0.0.1"
    )  # loopback by default since ADR-101; the image says 0.0.0.0 itself (tests/test_start_check.py)
    assert s.port == 2909
    assert s.debug is False
    assert s.log_level == "INFO"
    assert s.database_url == "sqlite+aiosqlite:////data/openartifact.db"
    assert str(s.data_dir) == "/data"
    assert s.is_production is True


def test_settings_is_production_false() -> None:
    """Debug mode makes settings report non-production."""
    s = bare_settings(debug=True)
    assert s.is_production is False


def test_settings_env_prefix() -> None:
    """Settings can be overridden via OPENARTIFACT_ prefixed env vars."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPENARTIFACT_HOST", "127.0.0.1")
        mp.setenv("OPENARTIFACT_PORT", "9999")
        mp.setenv("OPENARTIFACT_DEBUG", "true")
        s = bare_settings()
        assert s.host == "127.0.0.1"
        assert s.port == 9999
        assert s.debug is True


def test_settings_env_override_int() -> None:
    """Integer settings are parsed correctly from env."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPENARTIFACT_PORT", "8080")
        s = bare_settings()
        assert s.port == 8080


def test_settings_env_override_bool() -> None:
    """Boolean settings are parsed correctly from env."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPENARTIFACT_DEBUG", "true")
        s = bare_settings()
        assert s.debug is True


def test_settings_secret_key_default() -> None:
    """Default secret key is a placeholder."""
    s = bare_settings()
    assert s.secret_key == "change-me-in-production"


def test_settings_invalid_env_value() -> None:
    """Invalid port value raises validation error."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPENARTIFACT_PORT", "not-a-number")
        with pytest.raises(ValueError):
            bare_settings()


def test_the_security_and_limit_defaults_are_the_safe_ones() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]  # the real defaults, not the test helper's host
    assert s.api_token == "" and s.allowed_hosts == "" and s.cookie_secure == "auto"
    # open mode without a list answers to the loopback names only (SA-04)
    assert s.effective_host_list == ["localhost", "127.0.0.1", "[::1]"]
    assert s.csp_script_unsafe_inline is False  # inline scripts are an opt-out only
    assert (s.max_request_bytes, s.max_concurrent_runs, s.max_sse_subscribers) == (
        8 * 1024 * 1024,
        8,
        50,
    )


def test_the_security_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENARTIFACT_COOKIE_SECURE", "true")
    monkeypatch.setenv("OPENARTIFACT_MAX_CONCURRENT_RUNS", "2")
    monkeypatch.setenv("OPENARTIFACT_CSP_SCRIPT_UNSAFE_INLINE", "true")
    s = bare_settings()
    assert (s.cookie_secure, s.max_concurrent_runs, s.csp_script_unsafe_inline) == ("true", 2, True)
    monkeypatch.setenv("OPENARTIFACT_COOKIE_SECURE", "sometimes")
    with pytest.raises(ValueError, match="cookie_secure"):
        bare_settings()


def test_the_allowed_hosts_are_trimmed_lower_case_patterns() -> None:
    s = bare_settings(allowed_hosts=" Example.COM, *.Example.org ,,")
    assert s.allowed_host_list == ["example.com", "*.example.org"]
    assert s.effective_host_list == ["example.com", "*.example.org"]
    assert bare_settings(allowed_hosts="").allowed_host_list == []


def test_the_protected_branches_are_a_comma_list_of_names_and_empty_by_default() -> None:
    """The operator's list of branch names that no node moves or deletes (ADR-104, update of 2026-12-13; ADR-183 section 10)."""
    assert bare_settings().external_agents_protected_branches == ""
    assert bare_settings().external_agents_protected_branch_list == ()
    s = bare_settings(external_agents_protected_branches=" release , staging/blue,,  main ")
    assert s.external_agents_protected_branch_list == ("release", "staging/blue", "main")


def test_the_protected_branches_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES", "release,hotfix")
    assert bare_settings().external_agents_protected_branch_list == ("release", "hotfix")


def test_with_a_token_and_no_list_every_host_is_accepted_and_the_start_warns() -> None:
    s = bare_settings(
        allowed_hosts="", api_token="0123456789abcdef" * 2, secret_key="fedcba9876543210" * 2
    )
    assert s.effective_host_list == []
    assert s.security_warnings() == [
        "OPENARTIFACT_ALLOWED_HOSTS is empty: every Host header is accepted; name the host names the application is "
        "reached by"
    ]


def test_a_token_or_key_of_few_different_characters_is_reported_as_weak() -> None:
    weak = bare_settings(
        allowed_hosts="x.example", api_token="ab" * 16, secret_key="0123456789abcdef" * 2
    )
    assert [w.split(" ")[0] for w in weak.security_warnings()] == ["OPENARTIFACT_API_TOKEN"]
    weak_key = bare_settings(
        allowed_hosts="x.example", api_token="0123456789abcdef" * 2, secret_key="k" * 40
    )
    assert [w.split(" ")[0] for w in weak_key.security_warnings()] == ["OPENARTIFACT_SECRET_KEY"]
    assert (
        bare_settings(allowed_hosts="x.example", secret_key="k" * 40).security_warnings() == []
    )  # no token: no key in use


@pytest.mark.parametrize(
    ("token", "secret", "problems"),
    [
        ("", "change-me-in-production", []),  # open mode needs neither
        ("x" * 32, "k" * 40, []),
        ("x" * 32, "k" * 32, []),
        ("x" * 32, "k" * 31, ["OPENARTIFACT_SECRET_KEY must have at least 32 characters"]),
        ("", "short", []),  # open mode: the key is not used
        ("x" * 31, "k" * 40, ["at least 32 characters"]),
        ("x" * 32, "change-me-in-production", ["OPENARTIFACT_SECRET_KEY must be set"]),
        ("x" * 32, "", ["OPENARTIFACT_SECRET_KEY must be set"]),
        ("short", "", ["at least 32 characters", "OPENARTIFACT_SECRET_KEY must be set"]),
    ],
)
def test_security_problems_name_what_is_wrong(token: str, secret: str, problems: list[str]) -> None:
    found = bare_settings(api_token=token, secret_key=secret).security_problems()
    assert len(found) == len(problems)
    for message, expected in zip(found, problems, strict=True):
        assert expected in message


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "127.0.0.2", "::1", "[::1]", "localhost", "LOCALHOST", "::ffff:127.0.0.1"]
)
def test_loopback_without_a_token_starts_as_before(host: str) -> None:
    settings = bare_settings(host=host, api_token="")
    assert settings.listens_on_loopback is True
    assert settings.security_problems() == []


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "192.168.1.20", "10.0.0.5", "fe80::1", "box.lan", ""]
)
def test_a_bind_off_loopback_without_a_token_is_refused_and_names_both_ways_out(host: str) -> None:
    settings = bare_settings(host=host, api_token="")
    assert settings.listens_on_loopback is False
    [message] = settings.security_problems()
    assert "OPENARTIFACT_API_TOKEN" in message
    assert "OPENARTIFACT_ALLOW_OPEN_NETWORK=true" in message
    assert repr(host) in message or host == ""


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20"])
def test_a_bind_off_loopback_with_a_token_starts(host: str) -> None:
    settings = bare_settings(host=host, api_token="x" * 32, secret_key="k" * 40)
    assert settings.security_problems() == []


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20"])
def test_the_switch_lets_a_bind_off_loopback_start_without_a_token(host: str) -> None:
    settings = bare_settings(host=host, api_token="", allow_open_network=True)
    assert settings.security_problems() == []


def test_the_open_network_switch_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert bare_settings().allow_open_network is False
    monkeypatch.setenv("OPENARTIFACT_ALLOW_OPEN_NETWORK", "true")
    assert bare_settings().allow_open_network is True


def test_code_nodes_without_a_token_are_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert bare_settings().code_nodes_without_token is False
    monkeypatch.setenv("OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN", "true")
    assert bare_settings().code_nodes_without_token is True


@pytest.mark.parametrize(
    "change",
    [
        {"port": 0},
        {"port": 65536},
        {"log_level": "LOUD"},
        {"max_concurrent_runs": 0},
        {"max_sse_subscribers": 0},
        {"max_request_bytes": 0},
        {"code_output_limit_bytes": 0},
        {"http_response_limit_bytes": -1},
    ],
)
def test_settings_outside_their_bounds_are_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        bare_settings(**change)


def test_the_log_level_is_case_insensitive_and_keeps_its_default() -> None:
    assert bare_settings().log_level == "INFO"
    assert bare_settings(log_level="debug").log_level == "DEBUG"
    assert bare_settings(log_level=" Warning ").log_level == "WARNING"
