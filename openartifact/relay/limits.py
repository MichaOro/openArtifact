"""The limits of the relay (ADR-184, section 5.3), as the settings ``OPENARTIFACT_RELAY_*`` give them."""

from __future__ import annotations

from dataclasses import dataclass

from openartifact.config import Settings

MIB = 1024 * 1024


@dataclass(frozen=True)
class RelayLimits:
    """The numbers the relay holds a run to. The defaults are the ADR's estimates; ``tests/test_relay_limits.py`` keeps them equal to
    the defaults of the settings."""

    #: The largest request body, in bytes.
    max_request_bytes: int = 32 * MIB
    in_flight_per_token: int = 4
    in_flight_total: int = 16
    per_minute: int = 120
    per_run: int = 5000
    #: The bytes of answers a run may receive.
    response_bytes_per_run: int = 256 * MIB
    #: Seconds of silence between two chunks, and to connect.
    idle_seconds: float = 120
    connect_seconds: float = 10
    max_refusals: int = 20
    #: Requests with an unknown token that are answered in a minute, for the relay as a whole.
    unknown_per_minute: int = 120

    @classmethod
    def from_settings(cls, settings: Settings) -> RelayLimits:
        return cls(
            max_request_bytes=settings.relay_max_request_bytes,
            in_flight_per_token=settings.relay_in_flight_per_token,
            in_flight_total=settings.relay_in_flight_total,
            per_minute=settings.relay_requests_per_minute,
            per_run=settings.relay_requests_per_run,
            response_bytes_per_run=settings.relay_response_bytes_per_run,
            idle_seconds=settings.relay_idle_seconds,
            connect_seconds=settings.relay_connect_seconds,
            max_refusals=settings.relay_max_refusals,
            unknown_per_minute=settings.relay_unknown_tokens_per_minute,
        )
