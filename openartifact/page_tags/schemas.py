"""The shapes of the tags of the management pages (ADR-176): the limits, the tidy list an element is given, the pool as the API returns it."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from openartifact.schemas_common import UtcDateTime

#: At most this many tags on one element, each at most this long (the limits pipelines and actions had since ADR-069), and at most this
#: many tags in the pool of one page.
MAX_TAGS, MAX_TAG_LENGTH, MAX_PAGE_TAGS = 20, 32, 500


class Page(StrEnum):
    """A management page with a pool of tags; the value is the page's name in the paths (``/api/tags/agents``)."""

    AGENTS = "agents"
    GUARDS = "guards"
    PIPELINES = "pipelines"
    ACTIONS = "actions"


def tidy_name(value: str) -> str:
    """A tag name as it is kept: trimmed and every run of white space one space."""
    return " ".join(str(value).split())


def clean_tags(tags: list[str]) -> list[str]:
    """The tags an element is given, trimmed and without empty ones or repeats (the first spelling stays; case does not make a tag a new
    one); more than :data:`MAX_TAGS` or a name longer than :data:`MAX_TAG_LENGTH` is refused. Whether each is a tag of the page's pool is
    the service's question (``assign``)."""
    clean: list[str] = []
    for tag in tags:
        text = tidy_name(tag)
        if not text:
            continue
        if len(text) > MAX_TAG_LENGTH:
            raise ValueError(f"a tag has at most {MAX_TAG_LENGTH} characters")
        if text.casefold() not in (c.casefold() for c in clean):
            clean.append(text)
    if len(clean) > MAX_TAGS:
        raise ValueError(f"at most {MAX_TAGS} tags")
    return clean


#: The ``tags`` of a request that creates or changes an element: names of tags of the element's page (any case; not ids). The raw list
#: may hold 100 entries (repeats and empty ones are dropped first); the tidy list at most :data:`MAX_TAGS`.
TagNames = Annotated[list[str], Field(max_length=100), AfterValidator(clean_tags)]


class PageTagWrite(BaseModel):
    """Body of ``POST /api/tags/{page}`` and ``PATCH /api/tags/{page}/{tag}``: the name (trimmed, inner spaces made one)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


class PageTagRead(BaseModel):
    """A tag of a page's pool: ``used_by`` is how many elements of the page carry it."""

    id: str
    name: str
    used_by: int
    created_at: UtcDateTime


class PageTagsRead(BaseModel):
    """The pool of one page, by name (ignoring case); ``max_tags`` is how many the pool may hold."""

    page: Page
    tags: list[PageTagRead]
    max_tags: int = MAX_PAGE_TAGS


class PageTagDeleted(PageTagsRead):
    """The answer of a deletion: the pool as it is now and how many elements lost the tag."""

    removed_from: int
