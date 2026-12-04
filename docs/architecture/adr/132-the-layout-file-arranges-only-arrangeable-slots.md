# ADR-132: The layout file arranges only arrangeable slots

**Status:** Accepted  
**Date:** 2026-12-04  
**Supersedes:** — (in part: [ADR-131](131-core-distributions-slots-and-discovery.md) §2 "Order" and addendum 19 on the reach of the layout file)  
**Superseded by:** —  
**Amends:** [ADR-131](131-core-distributions-slots-and-discovery.md) (the layout file and the `hide` section reach only slots declared arrangeable)  
**Amended by:** —  
**Implemented in:** `openartifact_core/registry.py` (`Slot.arrangeable`, `declare_additive(..., arrangeable=)`, `declare_nested` inherits it, `freeze`, `_hide`, `NOT_ARRANGEABLE`, `HideRefused.section`, `describe(adaptation=True)`, `format_tree`), `openartifact_core/contract.py` (`DistributionContext.declare_additive`), `openartifact_core/regions.py` (`declare_region`: a page region is arrangeable), `openartifact/distribution.py` (the navigation and the rail), `openartifact/startup_findings.py` (`layout_hide_refused`, also for an order list); tests `tests/test_layout_arrangeable.py`, `tests/test_adapt_levels.py`  
**Affected chapters:** [building block view 5.8](../arc42/05-building-block-view/05.08-core-and-distributions.md), guides [extending](../../guides/extending.md), [operations](../../guides/operations.md), [slot reference](../../reference/slots.md)

## 1. Context

ADR-131 §2 gave the installation's layout file (`OPENARTIFACT_LAYOUT`) "per slot id a list of keys" that come first, and addendum 19 added
a `hide` section. `Registry.freeze` applied the order list to every additive slot. The file is documented as the way to arrange the user
interface, but it also reached slots whose order carries meaning: an order list for `http.middleware` moved the audit trail and the
access gate outside the security headers and the host check without any finding, one for `app.services` stopped the start with a message
that named the wrong cause, one for `lifecycle.steps` failed the start.

## 2. Decision

- **A slot is arrangeable only if its declaring side says so**: `declare_additive(..., arrangeable=True)`; the default is not. A page
  region (`declare_region`) and the four regions of the shell (`shell.region.*`) are arrangeable; a slot below a contribution
  (`declare_nested`) is arrangeable when its parent is.
- **Arrangeable are the slots of the user interface**: the navigation (`openartifact.nav` and its nested slots), the rail of the
  artifact dialog (`openartifact.artifact-dialog.rail.{fields,custom,actions}`), the regions of the shell and every page region of
  distribution 0, the header tools (`openartifact.shell.header-tools`) and the modules of every page (`openartifact.shell.modules`) among
  them. Every other slot is not (the HTTP stack, the services, the lifecycle, the migrations, the settings, the command line, the MCP
  slots, the events, the assets, `shell.styles` and `shell.scripts`, the forms, the tools, the node slots, the handbook documents and the
  checks of the startup findings). The generated [slot reference](../../reference/slots.md) marks each slot.
- **Only arrangeable slots take the order lists and the `hide` entries of the layout file.** An entry for any other slot is not applied;
  it is recorded in `Registry.hide_refused` (with `section` `"order"` or `"hide"`), logged as a warning and shown as the startup finding
  `layout_hide_refused` (subject `<slot>` for an order list, `<slot> <key>` for a hide entry; the sentence: *the slot is not arrangeable;
  the layout file arranges only the slots of the user interface*). An empty order list for such a slot gives no finding.
- **The order number given at `contribute` orders every slot as before**; only the layout file's reach changes.
- `openartifact registry` (text) shows `[arrangeable]` after a slot and a section *layout orders not applied*; the JSON form and
  `GET /api/system/registry` keep their schema (`describe(adaptation=True)` carries `arrangeable`).
- `CORE_API_VERSION` stays `1.1` ([ADR-135](135-the-public-surface-of-distribution-0-is-one-module.md)): the core has not been released yet,
  and the argument `arrangeable` is part of 1.1, the version it is first released with.

## 3. Consequences

- A typo or a copied entry in the layout file can no longer reorder the security middleware, the services or the start; it is a finding
  that names the slot.
- A distribution that declares a slot for its own user interface says `arrangeable=True`; a slot whose order is behaviour stays off.
- The adapt levels keep their meaning inside arrangeable slots (`hidable` may be hidden, `ordered` and `locked` may not); a level on a
  contribution in a slot that is not arrangeable has no effect on the layout file.
- With distribution 0 alone and no layout file nothing changes (golden tests unchanged). The list of arrangeable slots is pinned by
  `tests/test_layout_arrangeable.py::test_the_arrangeable_slots_of_distribution_0_are_this_list`; in the same file a layout file with an order for
  the middleware, the services and the steps is applied nowhere, gives one finding each, and the application starts.
