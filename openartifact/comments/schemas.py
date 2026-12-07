"""The shapes of a comment on its way in and out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from openartifact.schemas_common import BODY_MAX_LENGTH as BODY_MAX_LENGTH
from openartifact.schemas_common import UtcDateTime

#: A comment is at most ``BODY_MAX_LENGTH`` characters (``schemas_common``, like a card's body). What a run reads of
#: the comments is a different bound: one input of 64 KiB (ADR-064), and a larger one fails the node, it is never cut.
AUTHOR_MAX_LENGTH = 64
AUTHOR_KINDS = ("user", "api", "mcp", "run", "system", "assistant")
#: What a comment is (ADR-103): a normal one, a question to the user, or the answer to a question.
COMMENT, QUESTION, ANSWER = "comment", "question", "answer"
COMMENT_KINDS = (COMMENT, QUESTION, ANSWER)

AuthorName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=AUTHOR_MAX_LENGTH)
]


@dataclass(frozen=True)
class Author:
    """Who writes: a kind (``user``, ``api``, ``mcp``, ``run``, ``system``, ``assistant``), a name and, for a run, its execution."""

    kind: str
    name: str
    execution_id: str | None = None


#: Who may change the text of a comment (ADR-055 addendum, 2026-11-28): only whoever wrote it; an answer and a question never.
ANSWER_NOT_EDITABLE = "An answer cannot be edited"
QUESTION_NOT_EDITABLE = "A question cannot be edited"
FOREIGN_NOT_EDITABLE = "You can only edit your own comments"
#: Who may delete a comment (ADR-055 addendum, 2026-11-28): the same as who may edit it. An answer is not a comment but part of the history
#: (it was acknowledged and may have started a run): it is locked; a question was written by a node.
ANSWER_NOT_DELETABLE = "An answer cannot be deleted"
QUESTION_NOT_DELETABLE = "A question cannot be deleted"
FOREIGN_NOT_DELETABLE = "You can only delete your own comments"
#: The caller the browser's API stands for (``author_of("user")``): events go to the browser, so their ``editable`` is read for this one.
BROWSER = Author("user", "You")


def edit_refusal(kind: str, author_kind: str, author: str, caller: Author) -> str | None:
    """Why ``caller`` may not change the text of a comment (the message), or ``None`` when it may. A comment is its writer's: the caller
    must be of the same author kind AND carry the same name (a managed token writes under its own name, the browser as "You"). An
    answer was acknowledged and a question is written by a node, not by a person: neither is ever edited."""
    if kind == ANSWER:
        return ANSWER_NOT_EDITABLE
    if kind == QUESTION:
        return QUESTION_NOT_EDITABLE
    if (author_kind, author) != (caller.kind, caller.name):
        return FOREIGN_NOT_EDITABLE
    return None


def delete_refusal(kind: str, author_kind: str, author: str, caller: Author) -> str | None:
    """Why ``caller`` may not delete a comment (the message), or ``None`` when it may: the same rule as ``edit_refusal`` (only the writer's own
    comments; an answer and a question never, so the history stays whole)."""
    if kind == ANSWER:
        return ANSWER_NOT_DELETABLE
    if kind == QUESTION:
        return QUESTION_NOT_DELETABLE
    if (author_kind, author) != (caller.kind, caller.name):
        return FOREIGN_NOT_DELETABLE
    return None


def clean_body(value: str) -> str:
    """The text as written (line breaks and indentation kept), without the line breaks at its ends."""
    return value.strip("\r\n").replace("\r\n", "\n")


def _body(value: str) -> str:
    """The text as written (line breaks and indentation kept); only an empty one is refused."""
    if not value.strip():
        raise ValueError("A comment cannot be empty")
    return clean_body(value)


class CommentWrite(BaseModel):
    """Payload for adding a comment.

    ``author`` is honoured only for the administrative (environment) token: a managed token always writes under its
    own name and the browser as "You".
    """

    model_config = ConfigDict(extra="forbid")

    body: str = Field(max_length=BODY_MAX_LENGTH)
    author: AuthorName | None = None

    _check_body = field_validator("body")(_body)


class CommentUpdate(BaseModel):
    """Payload for changing the text of a comment."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(max_length=BODY_MAX_LENGTH)

    _check_body = field_validator("body")(_body)


#: The two decisions on a yes/no question (the request says them, the stored answer says ``approved`` or ``rejected``).
APPROVE, REJECT = "approve", "reject"
APPROVED, REJECTED = "approved", "rejected"


class QuestionWrite(BaseModel):
    """Payload for answering a question (ADR-103, ADR-105).

    A **free-text** question (*Ask the user*, ADR-150): the ``text``, required; the run goes on from the node in the pipeline that asked, so ``pipeline``, ``stage`` and
    ``action`` must not be sent. A **yes/no** question (*Ask yes or no*): ``decision`` (``approve`` or ``reject``) and an optional ``text``; the same
    holds for ``pipeline``, ``stage`` and ``action``. A question **without a block** (an *Ask the user* question written before ADR-150): the ``text`` and where the
    run that carries on starts, ``pipeline``, ``stage`` and ``action``, all required (an id or a name, like the other starts); there is no default. Which
    of the three applies is told by the question; the service refuses the wrong mix with 422.
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=BODY_MAX_LENGTH)
    pipeline: str | None = Field(default=None, min_length=1, max_length=200)
    stage: str | None = Field(default=None, min_length=1, max_length=200)
    action: str | None = Field(default=None, min_length=1, max_length=200)
    decision: Literal["approve", "reject"] | None = None
    author: AuthorName | None = None


class CommentRead(BaseModel):
    """A comment as the API shows it."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    body: str
    author_kind: str
    author: str
    execution_id: str | None
    #: ``comment``, ``question`` or ``answer`` (ADR-103).
    kind: str = COMMENT
    #: For an ``answer``: the id of its question.
    answers_id: str | None = None
    #: For a ``question``: whether an answer exists (it is open until then) and the id of that answer; derived when it is read.
    answered: bool = False
    answer_id: str | None = None
    #: Whether the CALLER may change the text (``edit_refusal``): derived when it is read, for the channel the request came in by.
    editable: bool = False
    #: Whether the CALLER may delete it (``delete_refusal``): the same rule as ``editable``, derived the same way.
    deletable: bool = False
    #: For a ``question``: it is a yes/no question (ADR-105, answered with a decision, not a text and a target); the block that carries on is never shown.
    approval: bool = False
    #: For a ``question``: it is a free-text question of *Ask the user* that carries on in the pipeline that asked (ADR-150): answered with a text only, no target.
    #: A question that has neither this nor ``approval`` is answered with a text and a target (ADR-103).
    continues: bool = False
    #: For the ``answer`` to such a question: ``approved`` or ``rejected``.
    decision: str | None = None
    created_at: UtcDateTime
    updated_at: UtcDateTime
