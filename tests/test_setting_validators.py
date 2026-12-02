"""The rules a node manifest can name for a setting (``check: <name>``): what each accepts and the plain words it refuses with. A value that
holds a ``${...}`` reference is judged when the node runs, so the rules for names and numbers let it through."""

from __future__ import annotations

import pytest

from openartifact.agents.board_tool_names import BOARD_TOOLS
from openartifact.graph.node_types import SettingError
from openartifact.graph.validators import MAX_DECLARED_VARIABLES, VALIDATORS

SECRET = r"^\$\{secret:NAME\} cannot be used in this setting: a secret is not a value of the run$"


@pytest.mark.parametrize(
    ("rule", "value"),
    [
        ("github_account", ""),
        ("github_account", "octo-org"),
        ("github_account", "${card.owner}"),
        ("github_id", "123456789"),
        ("github_id", "${node.Find.data.id}"),
        ("github_release", "latest"),
        ("github_release", "42"),
        ("github_release", "${node.Find.data.id}"),
        ("file_path", "docs/a.md"),
        ("hand_over_name", ""),
        ("hand_over_name", "current.md"),
        ("blocked_list", "users\norders.total\n\n"),
        ("board_tool_names", "get_artifact"),
        ("variable_names", "first\nsecond_name\n"),
    ],
)
def test_a_value_that_fits_its_rule_is_accepted(rule: str, value: str) -> None:
    VALIDATORS[rule](value)


@pytest.mark.parametrize(
    ("rule", "value", "message"),
    [
        ("github_account", "-bad", r"^An organization or user is a GitHub name such as octo-org$"),
        ("github_account", "a" * 40, r"^An organization or user is a GitHub name"),
        ("github_account", "${secret:NAME}", SECRET),
        ("github_id", "12a", r"^An ID is a whole number such as 42$"),
        ("github_id", "${secret:NAME}", SECRET),
        (
            "github_release",
            "v1",
            r"^A release ID is a whole number such as 42 \(Get release also takes latest\)$",
        ),
        ("github_release", "${secret:NAME}", SECRET),
        ("file_path", "a/../b", r"^A path must not contain '\.\.'$"),
        ("file_path", "a\\..\\b", r"^A path must not contain '\.\.'$"),
        ("file_path", "${secret:NAME}", SECRET),
        ("hand_over_name", "${secret:NAME}", SECRET),
        (
            "hand_over_name",
            "${node.A.output}",
            r"^The name is fixed: write it out \(for example current\)",
        ),
        (
            "blocked_list",
            "users;drop",
            r"^Line 1 of the blocked list is not 'table' or 'table.column'$",
        ),
        (
            "board_tool_names",
            "no_such_tool",
            rf"^'no_such_tool' is not a tool\. The tools: {BOARD_TOOLS[0]}",
        ),
        ("board_tool_names", "get_artifact\nnot a name", r"^Line 2 is not a tool name$"),
        (
            "variable_names",
            "\n".join(f"v{i}" for i in range(MAX_DECLARED_VARIABLES + 1)),
            rf"^At most {MAX_DECLARED_VARIABLES} variables$",
        ),
    ],
)
def test_a_value_that_does_not_fit_its_rule_is_refused_in_plain_words(
    rule: str, value: str, message: str
) -> None:
    with pytest.raises(SettingError, match=message):
        VALIDATORS[rule](value)
