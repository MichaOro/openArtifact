"""The dialog of the providers page and the code say the same about the kinds (ADR-184, 5.5): the scripts of the page keep the fixed address and the set of
the kinds that fix theirs as constants of their own, because a script cannot read the code; what is kept twice is compared here, so that a change of one
without the other is a red test and not a dialog that shows the wrong address."""

from __future__ import annotations

import re
from pathlib import Path

from openartifact.agents import client
from openartifact.models import ProviderKind

ROOT = Path(__file__).parent.parent / "openartifact"
KINDS_SCRIPT = (ROOT / "static/js/agents/provider-kinds.js").read_text(encoding="utf-8")
PAGE_SCRIPT = (ROOT / "static/js/agents/providers-page.js").read_text(encoding="utf-8")
TEMPLATE = (ROOT / "templates/providers.html").read_text(encoding="utf-8")


def test_the_address_the_dialog_shows_for_opencodes_service_is_the_fixed_one_of_the_code() -> None:
    assert client.OPENCODE_ZEN_URL == "https://opencode.ai/inference/openai/v1"
    assert f'"{client.OPENCODE_ZEN_URL}"' in KINDS_SCRIPT


def test_the_kinds_that_fix_their_address_in_the_script_are_those_of_the_code() -> None:
    fixed = re.search(r"FIXED_KINDS = \[([^\]]*)\]", KINDS_SCRIPT)
    assert fixed is not None
    in_script = {name.lower() for name in re.findall(r"\b([A-Z_]+)\b", fixed.group(1))}
    in_code = {
        kind.name.lower() for kind in ProviderKind if client.fixed_address(kind.value) is not None
    }
    assert in_script == in_code == {"openrouter", "opencode_zen"}


def test_every_kind_of_the_code_is_an_option_of_the_dialog_and_has_a_name_on_the_card() -> None:
    for kind in ProviderKind:
        assert f'<option value="{kind.value}">' in TEMPLATE, kind
        assert re.search(rf"\b{kind.value}: t\(", PAGE_SCRIPT), kind
