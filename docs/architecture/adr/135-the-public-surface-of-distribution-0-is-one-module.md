# ADR-135: The public surface of distribution 0 is one module

**Status:** Accepted  
**Date:** 2026-12-04  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-131](131-core-distributions-slots-and-discovery.md) (the *public interface of distribution 0* in its decision: what another distribution may import; the *not done* of addendum 19: `CORE_API_VERSION` stays `1.0`)  
**Amended by:** —  
**Implemented in:** `openartifact/extension.py` (re-exports only), `openartifact/navmodel.py` (`NAV_SLOT`, so that the module loads no composition), `openartifact_core/contract.py` (`CORE_API_VERSION = "1.1"`), `examples/notes-distribution/` (imports only the module and public names of the core; `openartifact>=0.3,<0.4` in `pyproject.toml`, `core=">=1.1,<2"` in its `Distribution`); tests `tests/test_extension_facade.py`, `tests/test_core_registry.py`  
**Affected chapters:** [building block view 5.8](../arc42/05-building-block-view/05.08-core-and-distributions.md), guide [extending](../../guides/extending.md#core-distributions-and-slots), [slot reference](../../reference/slots.md)

## 1. Context

Another distribution fills slots of distribution 0 and needs their ids and the types of their values. The example distribution took them
from seven internal modules (`openartifact.agents.tool_slot`, `openartifact.navmodel`, `openartifact.startup_findings` and four modules
below `openartifact.ui.regions`); `openartifact/__init__.py` exported only the version. Any internal move would have broken such a
distribution with no version saying so. The version of the core's contract was still `1.0`, although the slots `app.services`,
`cli.commands`, `mcp.tools`, `mcp.instructions`, `mcp.gate` and `events.types` and the argument `adapt` came after it, and the core has
not been released yet.

## 2. Decision

- **One module, `openartifact.extension`, is the public surface of distribution 0.** A name of `openartifact` is public only if it is in
  `openartifact.extension.__all__`; everything else under `openartifact.*` is internal and may change. The module only re-exports names
  of distribution 0 (the ids of its slots and the types of their values: `NAV_SLOT` and `NavLinkEntry`, `AGENT_TOOLS_SLOT` and `ToolSpec`,
  `FINDINGS_SLOT`, `CheckContext` and `Finding`, `HANDBOOK_SLOT`, the page regions the example fills); it holds nothing of its own, and
  importing it builds no registry and loads neither the composition nor the HTTP layers. It offers what the example needs, no more; a
  name is added when a distribution needs it. The public names of the core are those of `openartifact_core.__all__`.
- **Slot ids are strings.** Every slot of distribution 0, with its contract and its built-in contributions, is in the generated
  [slot reference](../../reference/slots.md); the module carries a constant for the slots the example fills.
- **The surface follows the version of the application**; there is no second version counter for distribution 0. Before 1.0 a minor
  version may break it (a name or slot that is removed or renamed, a type of a value that changes); a patch version does not. A
  distribution pins one minor version of the application in its package requirements (`openartifact>=0.3,<0.4`) and states the range of
  the core's contract in its `Distribution` (`core=">=1.1,<2"`).
- **`CORE_API_VERSION` is raised once, to `1.1`**, before the core is first released: it covers the slots and the argument named above
  and the argument `arrangeable` ([ADR-132](132-the-layout-file-arranges-only-arrangeable-slots.md)). From now on an addition that leaves
  every distribution working raises the minor number, a change a distribution has to follow the major one. The default range of
  `Distribution.core` stays `>=1.0,<2`; a distribution that uses anything of 1.1 states `>=1.1,<2`.
- **Only what has a user is in the offered contract.** Replaceable slots (`declare_replaceable`, `replace`, `provider`) and groups
  (`declare_group`) stay in the registry, but no slot uses them and the guide does not offer them. The adapt levels are described as what
  they do: they say what the layout file may do with a contribution (`hidable` may be hidden; `ordered` and `locked` differ in nothing
  else).
- **The example follows the rule**: it imports only `openartifact.extension` and public names of the core, and it states both ranges.

## 3. Consequences

- Internal modules of distribution 0 can move without breaking another distribution; a change of the module is a change of the
  application's version.
- `tests/test_extension_facade.py` checks that the module only re-exports and hands out the same objects as the internal modules, that
  importing it builds nothing, that the example and the Python code blocks of the guide import nothing else, that the example states its
  ranges, and that the example's range of the application names the running minor version or the one after it, so it cannot go stale
  unnoticed. It reads import statements: an import by name at run time (`importlib`) or a slot id written as a string is not seen.
- The example's range names one minor version of the application (0.3), the first that ships the module; it resolves next to a checkout
  of 0.3, so the example installs with `uv pip install ./examples/notes-distribution`. A later minor version needs the range raised, which
  `tests/test_extension_facade.py` reminds of.
- The browser side of the contract is not covered by this decision: `UI_API_VERSION`, the `ctx` facades of the client slots and what a
  foreign module that misbehaves does to a page. The guide names what is tested of it today.
