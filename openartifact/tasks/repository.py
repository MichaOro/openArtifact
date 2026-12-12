"""Persistence for board tasks. Receives an ``AsyncSession``; never creates its own."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import CreatedBy, Lane, Task
from openartifact.tasks.schemas import TaskCreate, TaskUpdate

# Below this distance between two neighbours the lane is renumbered before inserting between them.
MIN_POSITION_GAP = 1e-6


class PlacementError(ValueError):
    """The requested position refers to a task that is not in the target lane."""


#: The (pipeline, stage, action) an artifact starts with; all ``None`` until a pipeline is chosen.
Target = tuple[str | None, str | None, str | None]


class ParentError(ValueError):
    """The requested parent does not exist or would create a cycle."""


@dataclass
class UpdateResult:
    """Outcome of :meth:`TaskRepository.update`."""

    changed: set[str] = field(default_factory=set)
    #: True when other tasks of the lane got new positions (clients must resync).
    renumbered: bool = False


def board_order() -> tuple[Any, ...]:
    """The board order of a select of tasks joined with their lane (``outerjoin(Lane, Lane.key == Task.status)``): by lane (in the order of the
    board), then pinned first, then position (ties: newest first)."""
    return (
        Lane.position,
        Task.status,
        Task.pinned.desc(),
        Task.position,
        Task.created_at.desc(),
        Task.id,
    )


class TaskRepository:
    """Database access for :class:`~openartifact.models.Task`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        data: TaskCreate,
        *,
        status: str,
        state_id: str | None = None,
        created_by: CreatedBy = CreatedBy.USER,
        target: Target = (None, None, None),
    ) -> Task:
        """Insert a task at the top of lane ``status`` and flush so defaults are populated.

        ``target`` is the resolved (pipeline, stage, action) it starts with; the parent must exist; ``state_id`` is the card's state
        (ADR-097), already resolved by the service.
        """
        if data.parent_id is not None and await self.get(data.parent_id) is None:
            raise ParentError("Parent artifact not found")
        task = Task(
            id=str(uuid.uuid4()),
            number=await self._next_number(),
            title=data.title,
            body=data.body,
            status=status,
            state_id=state_id,
            position=await self._end_of_pins(status)
            if data.pinned
            else await self._top_position(status),
            pinned=data.pinned,
            parent_id=data.parent_id,
            pipeline_id=target[0],
            stage_id=target[1],
            action_id=target[2],
            created_by=created_by,
        )
        self._session.add(task)
        await self._session.flush()
        return task

    async def _next_number(self) -> int:
        """Hand out the next artifact number; numbers of deleted artifacts are never reused."""
        result = await self._session.execute(
            text("UPDATE task_number_seq SET last = last + 1 WHERE id = 1 RETURNING last")
        )
        return int(result.scalar_one())

    async def list_all(self) -> Sequence[Task]:
        """Return all tasks in board order: by lane (in the order of the board), then position (ties: newest first)."""
        result = await self._session.execute(
            select(Task)
            .outerjoin(Lane, Lane.key == Task.status)
            .where(
                Task.technical.is_(False)
            )  # the hidden card of a card-less dry run is not on the board (ADR-089)
            .order_by(*board_order())
        )
        return result.scalars().all()

    async def get(self, task_id: str) -> Task | None:
        """Return the task or ``None``."""
        return await self._session.get(Task, task_id)

    async def update(
        self,
        task: Task,
        data: TaskUpdate,
        *,
        start_at: Target | None = None,
        state_id: str | None = None,
    ) -> UpdateResult:
        """Apply the sent fields and, if requested, move/reorder the task.

        Placement rules:

        * ``before_id`` set: put the task right before that task (which must be in the
          target lane);
        * ``before_id`` explicitly ``null``: put it at the end of the target lane;
        * lane changed without ``before_id``: put it at the top of the target lane.

        Pinned cards (ADR-108) are the first block of a lane. ``pinned`` sent: a card that is pinned joins the end of the pinned block, one that is
        unpinned goes to the top of the unpinned part. A pinned card that changes its lane stays pinned and joins the end of the target lane's pinned block; an unpinned one lands at the top as before. A pinned
        card is only placed inside the pinned block, an unpinned one only below it: a ``before_id`` or an end that points into the other block
        is corrected to the nearest place of the card's own block.

        ``updated_at`` is only refreshed when something changed.
        """
        sent = data.model_fields_set
        result = UpdateResult()

        if "parent_id" in sent and data.parent_id != task.parent_id:
            await self._check_parent(task, data.parent_id)
            result.changed.add("parent_id")

        if start_at is not None and start_at != (task.pipeline_id, task.stage_id, task.action_id):
            task.pipeline_id, task.stage_id, task.action_id = start_at
            result.changed.add("pipeline")

        if state_id is not None and state_id != task.state_id:
            task.state_id = state_id
            result.changed.add("state_id")

        new_values: dict[str, str | None] = {}
        if "title" in sent and data.title is not None:
            new_values["title"] = data.title
        if "body" in sent:
            new_values["body"] = data.body
        if "status" in sent and data.status is not None:
            new_values["status"] = data.status
        for name, value in new_values.items():
            if getattr(task, name) != value:
                result.changed.add(name)

        target = new_values.get("status", task.status) or task.status
        lane_changed = target != task.status
        wanted_pin = task.pinned
        if "pinned" in sent and data.pinned is not None:
            wanted_pin = data.pinned
        pin_changed = wanted_pin != task.pinned
        if pin_changed:
            task.pinned = wanted_pin
            result.changed.add("pinned")
        if "before_id" in sent or lane_changed or pin_changed:
            await self._place(task, target, data, result)

        for name in result.changed - {"position", "parent_id", "pipeline", "state_id", "pinned"}:
            setattr(task, name, new_values[name])
        if "parent_id" in result.changed:
            task.parent_id = data.parent_id
        if result.changed or result.renumbered:
            await self._session.flush()
        return result

    async def delete(self, task: Task) -> int:
        """Delete a task. Its children lose their parent (they are not deleted).

        Returns the number of children that were detached.
        """
        children = (
            (await self._session.execute(select(Task).where(Task.parent_id == task.id)))
            .scalars()
            .all()
        )
        for child in children:
            child.parent_id = None
        await self._session.delete(task)
        await self._session.flush()
        return len(children)

    async def _check_parent(self, task: Task, parent_id: str | None) -> None:
        """A parent must exist and must not be the task itself or one of its descendants."""
        if parent_id is None:
            return
        if parent_id == task.id:
            raise ParentError("An artifact cannot be its own parent")
        seen: set[str] = set()
        current: str | None = parent_id
        while current is not None:
            if current == task.id:
                raise ParentError("The parent must not be a descendant of this artifact")
            if current in seen:  # defensive: a pre-existing cycle must not hang the request
                break
            seen.add(current)
            node = await self.get(current)
            if node is None:
                raise ParentError("Parent artifact not found")
            current = node.parent_id

    # ── ordering ──────────────────────────────────────────────────────

    async def _lane(self, status: str, *, exclude: str | None = None) -> list[Task]:
        query = select(Task).where(Task.status == status)
        if exclude is not None:
            query = query.where(Task.id != exclude)
        result = await self._session.execute(
            query.order_by(Task.pinned.desc(), Task.position, Task.created_at.desc(), Task.id)
        )
        return list(result.scalars().all())

    async def _top_position(self, status: str) -> float:
        lowest = (
            await self._session.execute(
                select(func.min(Task.position)).where(Task.status == status)
            )
        ).scalar()
        return 0.0 if lowest is None else float(lowest) - 1.0

    async def _end_of_pins(self, status: str) -> float:
        """The position after the last pinned card of the lane (positions are only compared inside a block, ADR-108)."""
        highest = (
            await self._session.execute(
                select(func.max(Task.position)).where(Task.status == status, Task.pinned.is_(True))
            )
        ).scalar()
        return 0.0 if highest is None else float(highest) + 1.0

    async def _place(self, task: Task, target: str, data: TaskUpdate, result: UpdateResult) -> None:
        others = await self._lane(target, exclude=task.id)
        pinned_above = sum(
            1 for t in others if t.pinned
        )  # the pinned block comes first (``_lane`` orders it so)
        before_id = data.before_id if "before_id" in data.model_fields_set else None
        explicit_end = "before_id" in data.model_fields_set and before_id is None

        if before_id is not None:
            index = next((i for i, t in enumerate(others) if t.id == before_id), None)
            if index is None:
                raise PlacementError("before_id must reference another task in the target lane")
            new_order = [t.id for t in others[:index]] + [task.id] + [t.id for t in others[index:]]
        elif explicit_end:
            new_order = [t.id for t in others] + [task.id]
        else:  # lane or pin changed, no explicit position: below the pins (the end of the pinned block, or the top of the unpinned part)
            new_order = [t.id for t in others[:pinned_above]] + [task.id]
            new_order += [t.id for t in others[pinned_above:]]

        # a card stays in its own block: a pinned one only among the pinned, the others only below them
        wanted = new_order.index(task.id)
        index = min(wanted, pinned_above) if task.pinned else max(wanted, pinned_above)
        if index != wanted:
            new_order.remove(task.id)
            new_order.insert(index, task.id)

        if target == task.status:
            current = [t.id for t in await self._lane(target)]
            if current == new_order:
                return  # already exactly there

        # the neighbours that count are those of the same block: positions are only compared inside a block
        block = [t for t in others if t.pinned == task.pinned]
        at = index if task.pinned else index - pinned_above
        prev = block[at - 1] if at > 0 else None
        nxt = block[at] if at < len(block) else None
        if prev is not None and nxt is not None and nxt.position - prev.position < MIN_POSITION_GAP:
            for i, other in enumerate(block):  # no room left between the neighbours
                other.position = float(i)
            result.renumbered = True
        if prev is None and nxt is None:
            position = 0.0
        elif prev is None:
            assert nxt is not None
            position = nxt.position - 1.0
        elif nxt is None:
            position = prev.position + 1.0
        else:
            position = (prev.position + nxt.position) / 2.0

        task.position = position
        result.changed.add("position")
