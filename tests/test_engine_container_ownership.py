"""The state of an owner of the run engine is written by that owner only. No module of ``engine/`` assigns to, deletes from or mutates what another
owner keeps, and none takes a container out of its owner to write it later through a local name. Whoever needs a change calls an operation of the
owner (``RunSlots.park``, ``QueueMirror.note_waiting``, ``Admission.try_begin_start`` ...).

The scan reads every module of ``engine/`` and knows the owners from one table: how a holder of an owner is named, which attributes hold its state,
and which class of which module may write them. Probes feed it the writes it must find, and a check keeps the table true to the owners."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

import pytest

from openartifact import engine

ENGINE_DIR = Path(engine.__file__).parent

#: The calls that change the container they are called on.
MUTATORS = frozenset(
    {
        "add",
        "discard",
        "pop",
        "popitem",
        "clear",
        "update",
        "append",
        "extend",
        "insert",
        "setdefault",
        "remove",
    }
)


@dataclass(frozen=True)
class Owner:
    """What one owner keeps and who may write it."""

    #: The module and the class that write the state (the owner's own).
    module: str
    cls: str
    #: The names a holder of the owner goes by in other code (``self._slots``, ``self.admission.slots``, a local ``slots``).
    holders: frozenset[str]
    #: The attributes that hold its state as containers: nobody else writes them and nobody else takes them out to write later.
    containers: frozenset[str]
    #: The attributes that hold one value: nobody else writes them, but they may be read.
    scalars: frozenset[str] = frozenset()
    #: Where the attributes are declared, when that is not the writing class (the shared signal is declared in ``state.py``).
    declared: tuple[str, str] | None = None


OWNERS = (
    Owner(
        "slots.py",
        "RunSlots",
        frozenset({"slots", "_slots"}),
        frozenset(
            {
                "starting",
                "jobs",
                "tails",
                "saved",
                "parked",
                "parked_cards",
                "stopping",
                "taken",
                "held_back",
            }
        ),
        frozenset({"parallel_limit", "max_runs"}),
    ),
    Owner(
        "queue_mirror.py",
        "QueueMirror",
        frozenset({"queue_mirror", "_queue_mirror"}),
        frozenset({"queued", "queuing", "waiting"}),
    ),
    Owner(
        "stop_switch.py",
        "StopGate",
        frozenset({"stop_gate", "_stop_gate"}),
        frozenset(),
        frozenset({"active"}),
    ),
    Owner(
        "quota.py",
        "QuotaGate",
        frozenset({"quota_gate", "_quota_gate"}),
        frozenset({"_weights", "_ledger"}),
        frozenset({"_total"}),
    ),
    Owner(
        "end_actions.py",
        "EndActions",
        frozenset({"ends", "_ends"}),
        frozenset({"_entries", "_open"}),
    ),
    # the one signal of the application's life: set once, by the waker that closes, read by everyone
    Owner(
        "waker.py",
        "Waker",
        frozenset({"state", "_state"}),
        frozenset(),
        frozenset({"closing"}),
        declared=("state.py", "EngineState"),
    ),
)


def _holder(node: ast.expr, owner: Owner) -> bool:
    """Whether ``node`` goes by the name of a holder of the owner: ``slots``, ``self.slots``, ``self.admission.slots``."""
    if isinstance(node, ast.Name):
        return node.id in owner.holders
    return isinstance(node, ast.Attribute) and node.attr in owner.holders


def _reached(expression: ast.expr, owner: Owner, names: frozenset[str]) -> ast.Attribute | None:
    """The attribute that the chain of attributes, subscripts and calls of ``expression`` takes from a holder of the owner, if it is one of
    ``names``."""
    node: ast.expr = expression
    while isinstance(node, ast.Attribute | ast.Subscript | ast.Call):
        if isinstance(node, ast.Attribute):
            if node.attr in names and _holder(node.value, owner):
                return node
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            node = node.func
    return None


def _written(node: ast.AST) -> list[ast.expr]:
    """What a statement or a call changes: the targets of an assignment, what is deleted, and what a mutating method is called on."""
    if isinstance(node, ast.Assign):
        return list(node.targets)
    if isinstance(node, ast.AugAssign):
        return [node.target]
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return [node.target]
    if isinstance(node, ast.Delete):
        return list(node.targets)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in MUTATORS
    ):
        return [node.func.value]
    return []


def _class_of(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str | None:
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.ClassDef):
            return node.name
    return None


def violations(source: str, module: str) -> list[str]:
    """Where the code of ``module`` writes the state of another owner, or takes a container of it out to write it later. The owner's own class in
    its own module is left alone."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found: list[str] = []
    for owner in OWNERS:
        own_module = module == owner.module
        written: set[ast.Attribute] = set()
        for node in ast.walk(tree):
            if own_module and _class_of(node, parents) == owner.cls:
                continue
            for target in _written(node):
                reached = _reached(target, owner, owner.containers | owner.scalars)
                if reached is not None:
                    written.add(reached)
                    found.append(f"{module}:{reached.lineno} writes {ast.unparse(target)}")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and node.attr in owner.containers
                and _holder(node.value, owner)
                and node not in written
                and not (own_module and _class_of(node, parents) == owner.cls)
            ):
                found.append(f"{module}:{node.lineno} takes out {ast.unparse(node)}")
    return sorted(set(found))


def test_no_module_of_the_engine_writes_or_takes_out_the_state_of_another_owner() -> None:
    modules = sorted(ENGINE_DIR.glob("*.py"))
    assert {"admission.py", "waker.py", "runner.py", "slots.py"} <= {path.name for path in modules}
    found = [
        line for path in modules for line in violations(path.read_text(encoding="utf-8"), path.name)
    ]
    assert found == []


@pytest.mark.parametrize(
    ("source", "module", "expected"),
    [
        ("self.admission.slots.starting.add(task_id)", "waker.py", 1),
        ("self.admission.slots.starting.discard(task_id)", "admission.py", 1),
        ("self.admission.queue_mirror.waiting[task_id] = execution_id", "admission.py", 1),
        ("self.queue_mirror.waiting.pop(task_id, None)", "admission.py", 1),
        ("del self._queue_mirror.queued[task_id]", "runner.py", 1),
        ("self._slots.jobs[task_id] = job", "runner.py", 1),
        ("self._slots.parked_cards.update({})", "waker.py", 1),
        ("self._slots.parallel_limit = 3", "runner.py", 1),
        ("self._slots.max_runs += 1", "runner.py", 1),
        ("self._stop_gate.active = True", "runner.py", 1),
        ("self._ends._entries.clear()", "runner.py", 1),
        ("self._state.closing = True", "runner.py", 1),
        ("jobs = self.admission.slots.jobs", "waker.py", 1),
        ("for job in self._slots.tails: pass", "runner.py", 1),
        ("slots.starting.add(task_id)", "waker.py", 1),
    ],
)
def test_the_scan_finds_a_write_into_the_state_of_another_owner(
    source: str, module: str, expected: int
) -> None:
    assert len(violations(source, module)) == expected, violations(source, module)


@pytest.mark.parametrize(
    ("source", "module"),
    [
        ("self._slots.begin_start(task_id)", "runner.py"),
        ("self.admission.try_begin_queued(entry)", "waker.py"),
        ("self.queue_mirror.note_waiting(task_id, execution_id)", "admission.py"),
        ("x = self._slots.parallel_limit", "runner.py"),
        ("if self._stop_gate.active: pass", "runner.py"),
        ("x = self._state.closing", "runner.py"),
        ("self.jobs = {}", "elsewhere.py"),
        ("walk.waiting.append(x)", "runner.py"),
    ],
)
def test_the_scan_leaves_the_operations_of_an_owner_and_the_reads_of_a_value_alone(
    source: str, module: str
) -> None:
    assert violations(source, module) == []


@pytest.mark.parametrize(
    ("source", "module", "expected"),
    [
        ("class RunSlots:\n    def f(self):\n        self.starting.add(x)\n", "slots.py", 0),
        (
            "class QueueMirror:\n    def f(self):\n        self.waiting[x] = y\n",
            "queue_mirror.py",
            0,
        ),
        ("class Waker:\n    def f(self):\n        self.state.closing = True\n", "waker.py", 0),
    ],
)
def test_an_owner_writes_its_own_state_in_its_own_class(
    source: str, module: str, expected: int
) -> None:
    assert len(violations(source, module)) == expected


@pytest.mark.parametrize(
    ("source", "module"),
    [
        ("class Waker:\n    def f(self):\n        self.state.closing = True\n", "runner.py"),
        ("class Other:\n    def f(self):\n        self.state.closing = True\n", "waker.py"),
        ("class Other:\n    def f(self):\n        self._slots.starting.add(x)\n", "slots.py"),
        (
            "class RunSlots:\n    def f(self):\n        self._queue_mirror.queued.clear()\n",
            "slots.py",
        ),
    ],
)
def test_the_exception_of_an_owner_is_its_class_in_its_module_and_nothing_else(
    source: str, module: str
) -> None:
    assert len(violations(source, module)) == 1


def _assigned_in(path: Path, cls: str) -> set[str]:
    """The attributes that the class gives a value: ``self.x = ...`` in its methods and ``x: T = ...`` in its body."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    (node,) = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls]
    names: set[str] = set()
    for inner in ast.walk(node):
        for target in _written(inner):
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
            ):
                names.add(target.attr)
        if isinstance(inner, ast.AnnAssign) and isinstance(inner.target, ast.Name):
            names.add(inner.target.id)
    return names


@pytest.mark.parametrize("owner", OWNERS, ids=lambda owner: owner.cls)
def test_the_table_names_attributes_that_the_owner_has(owner: Owner) -> None:
    """A name in the table that the owner does not have would make the scan pass for nothing."""
    module, cls = owner.declared or (owner.module, owner.cls)
    assigned = _assigned_in(ENGINE_DIR / module, cls)
    assert (owner.containers | owner.scalars) - assigned == set()


def test_the_table_has_the_containers_the_owners_hold() -> None:
    """The containers of the table are all the public mutable attributes of the two owners that have them."""
    for owner in OWNERS[:2]:
        assigned = _assigned_in(ENGINE_DIR / owner.module, owner.cls)
        public = {name for name in assigned if not name.startswith("_")}
        assert public == owner.containers | owner.scalars, owner.cls
