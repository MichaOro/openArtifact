"""The environment settings of distributions: the slot ``settings.env`` (ADR-131, addendum 11).

A distribution that reads settings from the environment contributes one :class:`EnvSettings`: a pydantic settings model. The model
has its own ``env_prefix``, derived from the name of the distribution: ``<root>_<NAME>_``, where ``<root>_`` is the prefix of the
*host's own* settings. The host marks its contribution with ``host=True`` (at most one); its prefix is the root and it keeps the
names it always had. A prefix that does not follow the rule is refused, and so are two models that claim one environment name.

The models are read once, at start (:func:`read_env_settings`), and the instances are then the distribution's to use. The names a
model claims (prefix and field, upper case) are *known* names: a start that reports names it does not know leaves them out
(:func:`claimed_names`). Only the names of the fields are ever shown (introspection), never a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import ValidationError
from pydantic_settings import BaseSettings

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from openartifact_core.registry import Registry

SETTINGS_SLOT = "settings.env"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    SETTINGS_SLOT: "the environment settings of the distributions: a settings model with its own prefix, read once at start",
}


class SettingsError(FailClosedError):
    """A settings model that breaks the rules of the slot: a value that is no :class:`EnvSettings`, a key that is not its distribution's
    name, a second host, a prefix off the rule, a name another model claims, no host, or a model that cannot be read. It names the
    distribution at fault, so the host refuses a foreign one as a whole and stops the start for its own (ADR-131 addendum 11, ADR-133)."""


@dataclass(frozen=True)
class EnvSettings:
    """One distribution's settings: ``model`` is a pydantic settings model with an ``env_prefix``; ``host`` marks the
    model of the host (its prefix is the root all others derive theirs from)."""

    model: type[BaseSettings]
    host: bool = False


@dataclass(frozen=True)
class Claim:
    """What one contribution claims: the distribution, its prefix (upper case) and the names of its fields."""

    distribution: str
    prefix: str
    fields: tuple[str, ...]
    host: bool

    @property
    def names(self) -> frozenset[str]:
        return frozenset(f"{self.prefix}{f.upper()}" for f in self.fields)


def prefix_for(root: str, distribution: str) -> str:
    """The prefix of a distribution that is not the host: ``<root><NAME>_`` (``-`` and ``.`` in the name become ``_``)."""
    return f"{root}{distribution.upper().replace('-', '_').replace('.', '_')}_"


def claims_of(registry: Registry, *, host: str | None = None) -> list[Claim]:
    """The claims of every contribution, in the order of the slot. Raises :class:`SettingsError`, naming the distribution at fault,
    for a value that is no :class:`EnvSettings`, a key that is not its distribution's name, a second host, a prefix off the rule, and a
    name claimed twice.

    ``host`` is the name of the host's distribution when the caller knows it (the application does): a model marked ``host=True`` by
    any other distribution is then that distribution's failure, and of a name claimed by the host and another, the other is at fault,
    whatever their order in the slot. Without it the later one in the order of the slot is at fault."""
    entries = []
    for c in registry.contributions(SETTINGS_SLOT):
        if not isinstance(c.value, EnvSettings):
            raise SettingsError(
                c.distribution, f"the settings of {c.distribution}/{c.key} are no EnvSettings"
            )
        if c.key != c.distribution:
            raise SettingsError(
                c.distribution,
                f"the settings of {c.distribution} are contributed under {c.key!r}: the key is the distribution's name",
            )
        if host is not None and c.value.host and c.distribution != host:
            raise SettingsError(
                c.distribution,
                f"more than one host settings model: {c.distribution} claims to be the host, the host is {host}",
            )
        entries.append((c.distribution, c.value))
    hosts = [d for d, v in entries if v.host]
    if len(hosts) > 1:
        raise SettingsError(hosts[-1], f"more than one host settings model: {', '.join(hosts)}")
    root = ""
    for _, v in entries:
        if v.host:
            root = str(v.model.model_config.get("env_prefix", "")).upper()
    claims: list[Claim] = []
    for d, v in entries:
        prefix = str(v.model.model_config.get("env_prefix", "")).upper()
        if not v.host:
            if not root:
                raise SettingsError(
                    d, f"the settings of {d} need the host's: its prefix is the root of the others"
                )
            if prefix != prefix_for(root, d):
                raise SettingsError(
                    d,
                    f"the settings of {d} have the prefix {prefix!r}; it has to be {prefix_for(root, d)!r}",
                )
        claims.append(Claim(d, prefix, tuple(v.model.model_fields), v.host))
    seen: dict[str, str] = {}
    for claim in claims:
        for name in sorted(claim.names):
            if name in seen:
                culprit = seen[name] if claim.distribution == host else claim.distribution
                raise SettingsError(
                    culprit,
                    f"the environment name {name} is claimed by {seen[name]} and by {claim.distribution}",
                )
            seen[name] = claim.distribution
    return claims


def claimed_names(registry: Registry) -> frozenset[str]:
    """Every environment name the settings models of the registry claim (prefix and field, upper case)."""
    names: set[str] = set()
    for claim in claims_of(registry):
        names |= claim.names
    return frozenset(names)


def read_env_settings(
    registry: Registry,
    ready: Mapping[str, BaseSettings] | None = None,
    *,
    host: str | None = None,
) -> dict[str, BaseSettings]:
    """The settings of every distribution that has some, by distribution name, each model read once. ``ready`` holds instances that
    exist already (the host's, which the application made first); those are used as they are. ``host`` is passed on to
    :func:`claims_of`. A model that cannot be read (a value in the environment it refuses) raises :class:`SettingsError` naming its
    distribution, with the fields and the kind of each error, never the value."""
    claims_of(registry, host=host)  # the rules, before anything is read
    ready = ready or {}
    found: dict[str, BaseSettings] = {}
    for c in registry.contributions(SETTINGS_SLOT):
        if c.distribution in ready:
            found[c.distribution] = ready[c.distribution]
            continue
        try:
            found[c.distribution] = c.value.model()
        except Exception as error:
            sentence = f"the settings of {c.distribution} cannot be read ({_kind_of(error)})"
            raise SettingsError(
                c.distribution, sentence
            ) from None  # the text of the error holds the value
    return found


def _kind_of(error: Exception) -> str:
    """The kind of an error that reading a model raised: its class and, for a validation, each field with the type of its error."""
    if isinstance(error, ValidationError):
        fields = ", ".join(
            f"{'.'.join(str(part) for part in e['loc'])} {e['type']}" for e in error.errors()
        )
        return f"{type(error).__name__}: {fields}"
    return type(error).__name__


def describe_settings(registry: Registry) -> list[dict[str, object]]:
    """What the settings contribute, as plain data: distribution, prefix and the names of the fields; never a value."""
    return [
        {
            "distribution": c.distribution,
            "prefix": c.prefix,
            "host": c.host,
            "fields": list(c.fields),
        }
        for c in claims_of(registry)
    ]
