# ADR-134: A file and a translation key belong to one distribution

**Status:** Accepted  
**Date:** 2026-12-04  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-131](131-core-distributions-slots-and-discovery.md) (addendum 3: "the first directory that has a name wins"; addendum 15: the warning about a shadowed file)  
**Amended by:** —  
**Implemented in:** `openartifact_core/assets.py` (`owners_first`, `file_conflicts`, `merge_locales`; the warning about shadowed files is gone), `openartifact/web/assets.py` (`install_assets`, `AssetsError`), `openartifact/app.py`; tests `tests/test_asset_ownership.py`, `tests/test_core_assets.py`, `tests/test_refusal_all_slots.py`  
**Affected chapters:** [building block view 5.8](../arc42/05-building-block-view/05.08-core-and-distributions.md), guide [extending](../../guides/extending.md)

## 1. Context

Templates and static files were looked up over the directories of `assets.templates` and `assets.static` in the order of the slot, and the
first directory that had a path won; a duplicate was a warning in the log. Distribution 0 contributes with order 100. A foreign distribution
that contributed with a smaller number and brought `components/header.html` replaced the page header, a part marked `locked`, with no
finding. Translations already followed a stricter rule (a key two distributions define refuses the later one), but "later" was the order
of the slot, so a smaller number won there too.

## 2. Decision

- **A template, a static file (by its relative path) and a translation key belong to one distribution, its owner.** The host owns every
  path and key it has. Among the others the owner is the one earlier in the load order of the registry (the ones others need first,
  otherwise by name).
- **A later distribution that brings a path or a key that is owned already is refused as a whole** (`AssetsError`, a startup finding that
  names the distribution, the path or key, and the owner). With several, the host refuses them one at a time from the earliest in the load
  order, so a distribution is measured only against the ones that stay.
- **The order number of `contribute_assets`, the layout file and the order in which distributions are found decide no conflict.** The
  number only sets the order in which the directories are searched, which matters for no path two of them have.
- **The language name** (`_name` in `<code>.json`, metadata of a file) stays with the owner; nothing is refused for it.
- There is no offered way to replace a single template, static file or text of another distribution.

## 3. Consequences

- What silently replaced a file before is now a refusal with a finding. A distribution puts its files under its own name (`notes/...`,
  `/static/notes/...`) and prefixes its text keys (`notes.`), as the example does; the texts of a navigation entry follow the navigation's
  keys (`nav.<key>.label`), so the key of the entry carries the name (`nav.notes.label`).
- Distribution 0 alone is unchanged (the asset golden is unchanged).
- Tests: `tests/test_asset_ownership.py` (a foreign page header and a foreign static file with a smaller number are refused and the host's
  stay; the host owns its paths whatever loads first or the layout says; of two foreign distributions the later in the load order is
  refused, not the larger name; a key of the host with a smaller number; the language name; the example keeps its files under its name).
