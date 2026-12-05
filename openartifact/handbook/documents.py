"""The documents other distributions add to the handbook (ADR-131, addendum 23): the slot ``openartifact.handbook.documents``.

A contribution is a directory (:class:`~pathlib.Path`) of pages ``<id>.md`` with the front matter of every handbook page
(:mod:`openartifact.handbook.index`). The ids of a distribution's pages start with ``<distribution>-``, so they cannot clash with a page
of the repository or of another distribution. The pages are read and checked at the start of the application; one that cannot be read,
a wrong id or a limit that is passed refuses the distribution as a whole (fail closed, add. 10). The sync of the handbook writes them
into the table together with the pages of the repository (an update of the handbook, as before: nothing is written at the start), and
the tools ``search_docs`` and ``read_doc`` find them there. This is data only: a distribution cannot change or hide a page of the
repository.
"""

from __future__ import annotations

from pathlib import Path

from openartifact.handbook.index import HandbookError, Page, load_pages
from openartifact.handbook.store import HandbookStoreError, check_limits
from openartifact_core import DistributionContext
from openartifact_core.contract import FailClosedError
from openartifact_core.registry import Registry

SLOT = "openartifact.handbook.documents"


class HandbookDocumentsError(FailClosedError):
    """A contribution to the handbook slot that cannot be used (fail closed, ADR-131 add. 10)."""


def declare(ctx: DistributionContext) -> None:
    ctx.declare_additive(
        SLOT,
        description="pages of the handbook of the assistant: a directory of <id>.md files whose ids start with <distribution>-; written by "
        "the next update of the handbook (additive)",
    )


def documents_of(registry: Registry) -> list[Page]:
    """The pages the distributions add, in the order of the slot. Raises :class:`HandbookDocumentsError` naming the distribution."""
    found: list[Page] = []
    owner: dict[str, str] = {}
    if not registry.has_slot(SLOT):
        return found
    for contribution in registry.contributions(SLOT):
        who = contribution.distribution
        if not isinstance(contribution.value, Path):
            raise HandbookDocumentsError(
                who,
                f"handbook documents {contribution.key!r} of {who} are no directory (Path): {contribution.value!r}",
                summary=f"its handbook documents {contribution.key!r} are no directory",
            )
        try:
            pages = load_pages(contribution.value)
            check_limits(list(pages.values()))
        except (HandbookError, HandbookStoreError, OSError) as error:
            raise HandbookDocumentsError(
                who,
                f"handbook documents {contribution.key!r} of {who} cannot be used ({type(error).__name__}: {error})",
                summary=f"its handbook documents {contribution.key!r} cannot be used ({type(error).__name__})",
            ) from error
        for page in pages.values():
            if not page.id.startswith(f"{who}-"):
                raise HandbookDocumentsError(
                    who,
                    f"handbook page {page.id!r} of {who} refused: its id has to start with '{who}-'",
                    summary=f"its handbook page {page.id!r} does not start with '{who}-'",
                )
            if page.id in owner:
                raise HandbookDocumentsError(
                    who,
                    f"handbook page {page.id!r} of {who} refused: the id is taken by {owner[page.id]}",
                    summary=f"its handbook page {page.id!r} has an id that {owner[page.id]} has taken",
                )
            owner[page.id] = who
            found.append(page)
    return found
