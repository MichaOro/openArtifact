# ADR-133: One refusal rule for every slot and for discovery; migrations stop the start

**Status:** Accepted  
**Date:** 2026-12-04  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-131](131-core-distributions-slots-and-discovery.md) (addenda 8, 9, 11, 13, 15, 22 and 28: what a failure of a foreign distribution does)  
**Amended by:** —  
**Implemented in:** `openartifact_core/contract.py` (`FailClosedError`), `openartifact_core/settings.py` (`SettingsError` is a `FailClosedError`), `openartifact_core/shell.py` (`check_template`, `check_shell`, `ShellError`, `ContainedParts`), `openartifact_core/regions.py` (`check_regions` uses `check_template`; `template_functions` draws the parts of other distributions contained), `openartifact_core/cli.py` (`commands_of`, `CommandError`), `openartifact_core/mcp.py` (`instructions_of`, `McpError`), `openartifact_core/loader.py` (`discover`, `Discovered.refused`), `openartifact_core/migrate.py` (`MigrationError.upgraded`; the caller names the host), `openartifact/distribution.py` (`build_core`: discovery refusals into `Registry.refused`), `openartifact/app.py` (`_create_app`, `StartRefusedError`, the application's `ContainedParts`), `openartifact/web/routes.py` (the shell's regions drawn contained), `openartifact/lifecycle.py` (`PartFailures`), `openartifact/startup_findings.py` (`part_draw_failed`), `openartifact/migrate.py` (`_upgrade`), `openartifact/start_check.py` (`other_chains_problem`), `openartifact/cli.py`, `scripts/docker-entrypoint.sh` (the exit code 2 of the migrations); tests `tests/test_refusal_all_slots.py`, `tests/test_refusals_as_findings.py`, `tests/test_settings_slots.py`, `tests/test_shell_assets.py`, `tests/test_cli_commands_slot.py`, `tests/test_mcp_slots.py`, `tests/test_core_migrate.py`  
**Affected chapters:** [building block view 5.8](../arc42/05-building-block-view/05.08-core-and-distributions.md), guide [extending](../../guides/extending.md#when-a-contribution-fails)

## 1. Context

ADR-131 addendum 15 promised one refusal rule for every slot: a foreign contribution that cannot be used refuses its distribution as a whole
and is a startup finding. The rule was carried by the type of the error: only a `FailClosedError` was caught while the application was built.
Six paths were outside it: a part of a shell region that is no component or has no template answered every page with 500; a wrong value in
`shell.styles` did the same; a `SettingsError` of a foreign model stopped the whole application; a `cli.commands` value that is no command was
logged and left out; an entry point that did not load was logged and left out, with no refusal and no finding; a foreign migration chain
that broke the rules ended `python -m openartifact.migrate` with a traceback, so the host's own chain did not run either.

## 2. Decision

**Two outcomes, written down, for a failure of a foreign distribution:**

1. **The distribution is refused as a whole, with a startup finding.** This is the rule, for every slot of the core, for the slots of
   distribution 0 and for discovery. `_create_app` builds the application again without it (once per refused distribution); the ones that
   need it are refused too. The finding names the distribution and the kind of the error, never its text (the text may hold a value).
   The same failure in distribution 0 or the core is `StartRefusedError`: one sentence and the exit code 2.
2. **The start stops with one sentence and the exit code 2.** This is the one exception: a migration chain of a foreign distribution
   that breaks a rule or fails. A half migrated schema is worse than no start. `python -m openartifact.migrate` writes
   `OpenArtifact cannot migrate: <sentence>; nothing was upgraded` (or `...; upgraded before it: <chains>`) and ends with the exit code 2;
   the image's start ends with the exit code 2 as well. A chain that breaks the rules stops the run before anything is upgraded. A revision
   that fails while the chains run leaves the chains before it at their head and the failing one at its last good revision; later chains
   do not run and nothing is rolled back. The start check then reports the chain (behind, or the rule it breaks), so the application does
   not start. The migration run and the start check are told which distribution is the host, as the application is: a foreign
   distribution that marks its settings model as the host's (`host=True`) changes nothing for the chains; it is refused when the
   application is built, like any fault in `settings.env`, and stops no migration.

**The error classes and what they mean.** A `FailClosedError` names the distribution that made the contribution; its one meaning is
*refuse this distribution* (foreign) or *do not start* (host, core). Its subclasses: `ServiceError`, `StackError`, `RouterError`,
`LifecycleError`, `RegionError`, `ShellError` (`check_shell`: a part of `shell.region.*` must be a `ShellComponent` whose template loads and
compiles; `shell.styles` and `shell.scripts` take `ShellAsset`s), `SettingsError` (a foreign `host=True` claim or an environment name two
models claim is the foreign one's fault; a model that cannot be read names the field and the kind of the error, never the value),
`CommandError` (`commands_of` raises for a value that is no `Command` of its key's name), `McpError` (also: `mcp.instructions` must be a
`str`), `EventCatalogueError`, `AssetsError`, `FormsError`, `NavigationError`, `KindsError`, `ToolSlotError`, `HandbookDocumentsError`.
`MigrationError` is deliberately **no** `FailClosedError`: it stops whoever made the chain.

**A part that fails only while a page is drawn.** The build loads and compiles the template of every part of the shell's regions and
of the page regions, so a missing template or one with a syntax error refuses its distribution. A template that compiles and fails while it
is drawn (an include of a template that is not there, an error in an expression, an undefined value) cannot be seen then. A part of a
foreign distribution is drawn contained (`ContainedParts`): it is drawn into a buffer and, when it fails, it is left empty and the page is
drawn without it; the log gets the kind of the error and the finding `part_draw_failed` names the distribution, the part (its key and slot)
and the kind of the error, once per part. The part stays empty for the rest of the process and is tried again after a restart. Drawing it
contained keeps the context an include gives the part (the page's variables, the loop variable, the translation function). It covers the parts of
`shell.region.*` and the part's own template in every page region (`region(slot)` and `render_region(slot)`). The parts of distribution 0
and the core are included as before, not contained: a failure in one of them fails its page.

**Discovery.** An entry point that does not load, or that gives no `Distribution`, is a refusal (`Discovered.refused`: the entry point's
name, the version of the package that announces it and the kind of the error) in `Registry.refused`, `openartifact registry`,
`GET /api/system/registry` and the startup findings; it is there once even when the application is built again.

**The guard.** `tests/test_refusal_all_slots.py::test_every_slot_of_the_core_and_discovery_has_a_foreign_failure_case` maps every slot of
the core and discovery to a test with a foreign failure (`FOREIGN_FAILURE`) and fails for a slot that has none, so a new slot of the core
cannot be added unguarded.

## 3. Consequences

- A wrong line in a contribution of an installed distribution can no longer take every page down or stop the application; it is a finding
  that names it. A route of the distribution that raises answers its own request through the host's error handling, like any route; a
  background task that fails is contained as before.
- Distribution 0 alone behaves as before: the golden tests are unchanged and a start without a foreign distribution has no finding.
- Known limits: `openartifact registry` builds the registry without the application, so it shows the refusals of loading and discovery, not
  the ones found while the application is built (services, shell, settings, commands); those are in the findings and in
  `GET /api/system/registry`. The text of the error of a failing revision of a foreign chain is logged at debug level only. `ShellError`,
  `CommandError`, `check_shell` and `Discovered` are not among the public names of `openartifact_core`. A template that a page region's
  contract names in a part's `config` (the panel of a tab, the cell of a column) is neither checked when the application is built nor drawn
  contained: when it is missing or fails, its page answers with an error.
- A step or task that fails only in the lifespan is still contained, not refused (ADR-131 addendum 15): the application is built already.
