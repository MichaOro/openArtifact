"""The unknown-name findings of the start, pinned before the settings became a slot (ADR-131, addendum 11): the same names give
the same findings, word for word."""

from __future__ import annotations

from openartifact.startup_findings import known_names, unknown_settings

NAMES = [
    "OPENARTIFACT_LOG_LEVLE",
    "OPENARTIFACT_PROT",
    "OPENARTIFACT_API_TOCKEN",
    "openartifact_data_dirr",
    "OPENARTIFACT_PORT",
    "OPENARTIFACT_COMPLETELY_DIFFERENT_THING",
    "OPENARTIFACT_TAG",
    "OPENARTIFACT_RUNNER_X",
    "PATH",
]

GOLDEN = [
    (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_API_TOCKEN",
        "OPENARTIFACT_API_TOCKEN is not a setting of OpenArtifact and is ignored. Did you mean "
        "OPENARTIFACT_API_TOKEN?",
        "OPENARTIFACT_API_TOKEN",
    ),
    (
        "unknown_setting",
        "notice",
        "OPENARTIFACT_COMPLETELY_DIFFERENT_THING",
        "OPENARTIFACT_COMPLETELY_DIFFERENT_THING is not a setting of OpenArtifact and is ignored.",
        None,
    ),
    (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_DATA_DIRR",
        "OPENARTIFACT_DATA_DIRR is not a setting of OpenArtifact and is ignored. Did you mean "
        "OPENARTIFACT_DATA_DIR?",
        "OPENARTIFACT_DATA_DIR",
    ),
    (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_LOG_LEVLE",
        "OPENARTIFACT_LOG_LEVLE is not a setting of OpenArtifact and is ignored. Did you mean "
        "OPENARTIFACT_LOG_LEVEL?",
        "OPENARTIFACT_LOG_LEVEL",
    ),
    (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_PROT",
        "OPENARTIFACT_PROT is not a setting of OpenArtifact and is ignored. Did you mean "
        "OPENARTIFACT_PORT?",
        "OPENARTIFACT_PORT",
    ),
]


def test_the_findings_for_a_set_of_names_are_pinned() -> None:
    found = [
        (f.code, f.severity, f.subject, f.message, f.suggestion) for f in unknown_settings(NAMES)
    ]
    assert found == GOLDEN


def test_the_known_names_are_the_fields_of_the_settings_with_the_prefix() -> None:
    from openartifact.config import Settings

    assert known_names() == {f"OPENARTIFACT_{n}".upper() for n in Settings.model_fields}
