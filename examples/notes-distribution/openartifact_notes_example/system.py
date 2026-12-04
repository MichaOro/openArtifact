"""What the example adds to the findings of the start (ADR-131, addendum 25): one check. The window of the system shows what it finds like any
other finding, with the name of the distribution; a check that raises would be reported and the start would go on."""

from __future__ import annotations

from collections.abc import Iterable

from openartifact.startup_findings import CheckContext, Finding
from openartifact.ui.regions.system import FINDINGS_SLOT
from openartifact_core import DistributionContext


def folder_missing(context: CheckContext) -> Iterable[Finding]:
    """A notice while the folder for the notes is not there; the example writes no notes, so it stays a notice."""
    folder = context.settings.data_dir / "notes"
    if not folder.is_dir():
        yield Finding(
            "folder_missing",
            "notice",
            "notes",
            "The folder for notes does not exist yet; it is made when the first note is written.",
        )


def contribute(ctx: DistributionContext) -> None:
    ctx.contribute(FINDINGS_SLOT, "notes-folder", folder_missing, order=1000)
