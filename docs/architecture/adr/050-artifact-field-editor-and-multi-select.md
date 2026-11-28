# ADR-050: The artifact field editor in two panes; multi select; renamed options keep their values

**Status:** Accepted  
**Date:** 2026-11-23  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-044](044-artifact-fields.md)  
**Implemented in:** migration 0039 (`artifact_fields.multiple`); `artifact_fields/rules.py` (`multiple`, one option is enough), `artifact_fields/schemas.py` (`FieldBase`, `renamed_options`), `artifact_fields/service.py` (`_carried`); `static/js/artifact-fields/` (`fields-editor.js`, `model.js`), `static/js/components/sortable.js`, `static/js/components/action-menu.js` (inside an open dialog), `static/js/tasks/field-rail.js`, `templates/index.html`, `css/artifact-fields.css`  
**Affected chapters:** guides [concepts](../../guides/concepts.md), [API reference](../../guides/api-reference.md)

## 1. Context

The *Artifact fields* dialog was one long column of field forms; options were a text area with one value per line; the
order was changed with arrow buttons; a choice held one value. The owner asked for the field settings of GitHub Projects.

## 2. Decision

- **Two panes:** the fields as a list on the left (a grip to reorder, a click to choose one, *Add field*), the chosen
  field's settings on the right: name, the reference pipelines read (fixed once saved, so `${card.NAME}` keeps working),
  field type (Text, Number, Yes / no, Single select, Multi select), what the type needs, the default, *Remove field*.
- **Options of a select** are rows: a grip, the text (a click edits it in place: `InlineName`), and a menu with *Rename*
  and *Delete*; *Add option* adds a row to type into. An empty or duplicate option (ignoring case) is refused at the row.
- **Order** of fields and options: drag the grip (the rest of a row stays a click), or focus it and press ArrowUp /
  ArrowDown (`Sortable`, reusable). The list order is what is saved.
- **Multi select:** a choice with `multiple` holds a list of its values (on the card: one box per value; in a run:
  `${card.tags}` is the JSON list). A choice may have one option.
- **Renamed options keep the values:** the editor sends `renamed_options` ({old: new}) with the field; the artifacts'
  values follow. A deleted option's values go (like a removed field's); a single value becomes a list of one when the
  field turns multi, and back when one value is left; anything that does not fit is still refused (409).
- **Saving:** nothing is saved before *Save* (one `PUT` of the whole list). The footer says *Unsaved changes*; *Cancel*,
  Escape or the close button with unsaved changes ask first (*Keep editing* / *Discard*).
- `ActionMenu` opens inside an open dialog, so menus work in dialogs at all.
- **Add field:** with fields defined it is the page's usual create button, top right and in the accent colour; with none,
  the dialog is one invitation with that button. The lead text is two lines, broken after its first sentence.
- **The rail of the artifact dialog:** *Fields* is a navigation entry of a new kind, `NavGroup` (`web/navigation.py`,
  `components/nav.html`, `components/nav-group.js`): the same section and list classes as a link with sub-entries in the
  main navigation, filled by the page, hidden until fields exist. With the rail open the fields hang below it, indented;
  with the rail collapsed a click opens them as a popover beside the icon, like the Lane entry opens its list. Each field
  shows its reference (`${card.NAME}`). The dialog of a saved artifact is sized from its content (text and rail): opening or closing the fields, or a change
  of the field list while they are open, sizes it again (`ArtifactDialog.refit`), so it grows with its navigation as it
  does with its text, up to 90 % of the window; only beyond that the rail scrolls.
- **References while editing:** the `${` suggestions of the node editors offer the fields as `card.NAME`; the node keeps
  the reference as typed, and a run's context (History) shows what it resolved to.

## 3. Consequences

- A field's reference cannot be renamed in the editor; a new field with the old values moved would be a future feature.
- The card shows a multi select as boxes; long option lists would want a compact picker later.

## 4. Addendum 1 (2026-11-28): the rail got taller, and the test of the growing dialog follows

`test_the_dialog_grows_with_its_navigation_and_shrinks_again` was written when the rail held Lane, Parent, Pipeline, Stage, Action and the
fields. The owner's decisions since then added rows: the card state (ADR-097, `d0c12f1`), the labels (ADR-098, `fca9b34`, the commit from which
the test was red, measured: green at `e7ba3cf` and `d0c12f1`, red at `fca9b34`) and *Pin card* (ADR-108). Measured at HEAD: with four fields open the rail needs 970 px plus
97 px of header and footer = 1067 px; the rule above (at most 90 % of the window) gives 990 px at 1100 px, so the rail scrolls there, as the rule says
("only beyond that the rail scrolls"; `test_beyond_the_window_the_dialog_stops_growing_and_the_rail_scrolls` pins that). The rule and the code are
unchanged and right; the premise "1100 px are enough for four fields" was outdated, so the test now uses 1300 px (1067 / 0.9 = 1186 px is the smallest
window without scrolling rail). No code changed.
