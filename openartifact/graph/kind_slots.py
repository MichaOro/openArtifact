"""Kinds of nodes through slots (ADR-131, addendum 7).

Distribution 0 declares four additive slots through which a distribution that needs it adds a kind of node:

* :data:`MANIFESTS_SLOT`: a directory of ``<kind>.yaml`` manifests (with the optional ``_shared.yaml`` and ``_menu.yaml`` of
  :mod:`openartifact.graph.manifest`), a :class:`~openartifact.graph.manifest.NodeManifest` or an iterable of them.
* :data:`EXECUTORS_SLOT`: key = the kind, value = an executor (``async (node, limits, view) -> NodeResult``) or a
  :class:`~openartifact.engine.executors.Registered` when the kind leaves by the single *Next* output.
* :data:`VALIDATORS_SLOT`: key = the name a manifest writes as ``check:``, value = ``(str) -> None`` raising ``SettingError``.
* :data:`CLIENT_FUNCTIONS_SLOT`: key = ``<category>.<name>``, value = ``(category, name)``; the function has to exist in the editor.

The ``behaviour`` of a manifest stays one of the eight shipped ones (it is closed in the manifest model), so there is no slot for it.

Distribution 0 contributes its own kinds through the same slots (order 100). They are loaded into the module tables
(``NODE_TYPES``, ``EXECUTORS``, ``VALIDATORS``, ``CLIENT_FUNCTIONS``) when the package is imported, as before; :func:`kinds_of` therefore
skips them and reads only what other distributions added. The result belongs to one registry: nothing is written to the shipped tables
until :func:`activate` puts the extra kinds of the application being built into ``NODE_TYPES`` and ``EXECUTORS``, replacing the extras
of the application activated before (so building a second application never inherits the first one's kinds).

A contribution that cannot be used (a duplicate name of a kind, a rule or a function, a manifest that cannot be read, a kind of a malformed
name, an executor of no kind or that cannot be called) is fail closed (ADR-131, addendum 15): a :class:`KindsError` names the distribution,
which the host then refuses as a whole (a foreign one) or does not start (its own).
The database does not list the kinds (migration 0103 removed ``ck_graph_nodes_kind``): a node of an extra kind is stored like any other,
as long as its kind is registered; a stored node of a kind nobody registers any more is read as an unknown kind (``node_types.unknown_type``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openartifact.engine import executors as executor_table
from openartifact.engine.executors import Registered
from openartifact.graph import manifest as manifests
from openartifact.graph import node_types as node_table
from openartifact.graph.manifest import ManifestError, NodeManifest
from openartifact.graph.node_types import NodeType
from openartifact.graph.validators import VALIDATORS
from openartifact_core import DistributionContext, FailClosedError, Registry

NAME = "openartifact"
MANIFESTS_SLOT = f"{NAME}.node-manifests"
EXECUTORS_SLOT = f"{NAME}.node-executors"
VALIDATORS_SLOT = f"{NAME}.node-validators"
CLIENT_FUNCTIONS_SLOT = f"{NAME}.node-client-functions"


class KindsError(FailClosedError):
    """A contribution to the slots of the kinds of nodes that cannot be used."""


def _refuse(distribution: str, what: str, why: str) -> KindsError:
    return KindsError(
        distribution, f"{what} of {distribution} refused: {why}", summary=f"{what} refused: {why}"
    )


#: What the name of an extra kind looks like (the stored column is short).
KIND_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


@dataclass
class KindSet:
    """The extra kinds one registry adds: their node types and executors, by kind."""

    node_types: dict[str, NodeType] = field(default_factory=dict)
    executors: dict[str, Registered] = field(default_factory=dict)


#: The kinds the application activated last (so the next activation takes them out again).
_active = KindSet()


def builtin_executors() -> dict[str, Registered]:
    """The executors of distribution 0: the table without what an activation added."""
    return {str(k): v for k, v in executor_table.EXECUTORS.items() if k not in _active.executors}


def builtin_kinds() -> set[str]:
    return {str(k) for k in node_table.NODE_TYPES if k not in _active.node_types}


def declare(ctx: DistributionContext) -> None:
    """Declare the slots and contribute the kinds of distribution 0."""
    ctx.declare_additive(
        MANIFESTS_SLOT,
        description="the kinds of nodes: a directory of manifests, a manifest object or an iterable of them",
    )
    ctx.declare_additive(EXECUTORS_SLOT, description="the executors of kinds of nodes, by kind")
    ctx.declare_additive(
        VALIDATORS_SLOT, description="the rules a manifest may name as check, by name"
    )
    ctx.declare_additive(
        CLIENT_FUNCTIONS_SLOT,
        description="the editor functions a manifest may name, as <category>.<name>",
    )
    ctx.contribute(MANIFESTS_SLOT, NAME, manifests.NODES_DIR, order=100)
    for kind, executor in builtin_executors().items():
        ctx.contribute(EXECUTORS_SLOT, kind, executor, order=100)
    for rule, check in VALIDATORS.items():
        ctx.contribute(VALIDATORS_SLOT, rule, check, order=100)
    for category, names in manifests.CLIENT_FUNCTIONS.items():
        for name in names:
            ctx.contribute(CLIENT_FUNCTIONS_SLOT, f"{category}.{name}", (category, name), order=100)


def _manifests_of(value: object) -> list[NodeManifest]:
    if isinstance(value, Path):
        return manifests.read_all(value)
    if isinstance(value, NodeManifest):
        return [value]
    if isinstance(value, Iterable) and not isinstance(value, str | bytes):
        found = list(value)
        if not all(isinstance(m, NodeManifest) for m in found):
            raise ManifestError("an item of the contribution is no node manifest")
        return found
    raise ManifestError(f"{value!r} is neither a directory nor a node manifest")


def _extra_rules(registry: Registry) -> dict[str, Callable[[str], None]]:
    found: dict[str, Callable[[str], None]] = {}
    for c in registry.contributions(VALIDATORS_SLOT):
        if c.distribution == NAME and c.key in VALIDATORS:
            continue
        if c.key in VALIDATORS or c.key in found:
            raise _refuse(c.distribution, f"rule {c.key!r}", "the name is taken")
        if not callable(c.value):
            raise _refuse(c.distribution, f"rule {c.key!r}", "it is not callable")
        else:
            found[c.key] = c.value
    return found


def _extra_functions(registry: Registry) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for c in registry.contributions(CLIENT_FUNCTIONS_SLOT):
        if c.distribution == NAME:
            continue
        try:
            category, name = c.value
        except (TypeError, ValueError) as error:
            raise _refuse(
                c.distribution, f"client function {c.key!r}", "not (category, name)"
            ) from error
        taken = manifests.client_functions(str(category)) + tuple(found.get(str(category), ()))
        if name in taken:
            raise _refuse(c.distribution, f"client function {c.key!r}", "the name is taken")
        found.setdefault(str(category), []).append(str(name))
    return {k: tuple(v) for k, v in found.items()}


def kinds_of(registry: Registry) -> KindSet:
    """The kinds other distributions add to ``registry``, built and checked; nothing global is written. A contribution that cannot
    be read, a kind whose name is taken or malformed and an executor of no known kind raise a :class:`KindsError` (fail closed)."""
    result = KindSet()
    if not registry.has_slot(MANIFESTS_SLOT):
        return result
    rules = _extra_rules(registry)
    functions = _extra_functions(registry)
    taken = builtin_kinds()
    owner: dict[str, str] = {}
    groups = manifests.menu_groups()
    with manifests.extra_names(rules, functions):
        for c in registry.contributions(MANIFESTS_SLOT):
            if c.distribution == NAME and c.value == manifests.NODES_DIR:
                continue
            try:
                shared = manifests.load_shared(c.value) if isinstance(c.value, Path) else {}
                if isinstance(c.value, Path):
                    for group in manifests.menu_groups(c.value):
                        if group not in groups:
                            groups.append(group)
                offered = _manifests_of(c.value)
                for m in offered:
                    if not KIND_NAME.fullmatch(m.kind):
                        raise _refuse(
                            c.distribution,
                            f"kind {m.kind!r}",
                            "the name is not a lower-case name of up to 32 characters",
                        )
                    if m.kind in taken or m.kind in owner:
                        raise _refuse(
                            c.distribution,
                            f"kind {m.kind!r}",
                            f"the name is taken by {owner.get(m.kind, NAME)}",
                        )
                    result.node_types[m.kind] = node_table.build(m, shared, groups)
                    owner[m.kind] = c.distribution
            except (ManifestError, ValueError, OSError) as error:
                raise KindsError(
                    c.distribution,
                    f"kinds of {c.distribution} refused: {error}",
                    summary=f"its kinds cannot be read ({type(error).__name__})",
                ) from error
    own_executors = set(builtin_executors())
    for c in registry.contributions(EXECUTORS_SLOT):
        if c.key in own_executors:
            if c.distribution != NAME:
                raise _refuse(c.distribution, f"executor {c.key!r}", "the kind is taken")
            continue
        if c.key not in result.node_types:
            raise _refuse(c.distribution, f"executor {c.key!r}", "no manifest declares this kind")
        value: Any = c.value
        if isinstance(value, Registered):
            result.executors[c.key] = value
        elif callable(value):
            result.executors[c.key] = Registered(value)
        else:
            raise _refuse(c.distribution, f"executor {c.key!r}", "not callable")
    return result


def activate(kinds: KindSet) -> None:
    """Make ``kinds`` the extra kinds of the process: the extras activated before are taken out first."""
    global _active
    for kind in _active.node_types:
        node_table.NODE_TYPES.pop(kind, None)
    for kind in _active.executors:
        executor_table.EXECUTORS.pop(kind, None)
    _active = KindSet()
    for kind, node in kinds.node_types.items():
        node_table.NODE_TYPES[kind] = node
    for kind, executor in kinds.executors.items():
        executor_table.EXECUTORS[kind] = executor
    _active = KindSet(dict(kinds.node_types), dict(kinds.executors))
