# ADR-059: One catalog of UI building blocks

**Status:** Accepted  
**Date:** 2026-11-24  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-036](036-ui-conventions-and-lane-settings.md) (the destructive look is one variant of the catalog; its rules stay)  
**Amended by:** [ADR-062](062-configuration-windows-as-data.md), [ADR-065](065-every-window-is-a-form-manifest.md), [ADR-069](069-management-pages.md), [ADR-074](074-setting-row-and-durations.md), [ADR-075](075-execute-command-node.md), [ADR-077](077-markdown-in-long-texts.md) (addenda in this record: dialogs sized by their content; a window that saves carries its name in its title)  
**Implemented in:** `static/css/tokens.css` (the `--btn-*` and `--button-primary-*` tokens, `--color-pulse`), `static/css/forms.css` (`.button` and its variants, `.chip-button`, the one disabled look), `static/css/components.css` (`.icon-button`, `.task-tab`), `static/css/avatar.css`; tests `tests/e2e/test_ui_catalog.py`  
**Affected chapters:** [UI catalog guide](../../guides/ui-catalog.md), [Extending](../../guides/extending.md), arc42 [05.04](../arc42/05-building-block-view/05.04-frontend-components.md)

## 1. Context

The same complaint kept coming back, one control at a time: a button that is dark on dark in the dark theme, a
"Start processing" that is purple on a dark card, a "Close" that looked different from the others, a disabled button that
could not be read. Each was fixed where it was seen. The cause was that a control's look was decided per feature: ad-hoc
classes (`.card-run`, `.history__filter-button`, `.ge-stage__add`), an `opacity` for every disabled state (and two of them
stacked on one button), and colours picked where they were used. Every new dialog repeated the risk, and a third party
that extends the application (a node kind, a page, later a community hub) would have had to guess which classes to use and
would have re-invented its own buttons, each with its own dark mode.

## 2. Decision

**Every control of the interface comes from one catalog with one definition.** A feature does not style a control; it
picks a catalog component and, where nothing fits, adds a variant to the catalog.

- **A small set of components.** Buttons (`.button` with `--primary`, `--ghost` for the outlined secondary, `--danger`,
  `--sm`; `.is-danger` for anything that deletes or discards), `.icon-button`, `.chip-button` (a pill: a toggle with
  `aria-pressed`, or a small action), tabs (`.task-tab`), navigation entries (`.nav-link`), menu items and popover options,
  and the other building blocks that already live in `static/js/components/` and the shared stylesheets (dialogs, popovers,
  the avatar, the info tip, the switch). The [guide](../../guides/ui-catalog.md) lists them with what to use when.
- **One token set, two themes.** Colour and state come from tokens (`tokens.css`); the button tokens (`--btn-*`,
  `--button-primary-*`) are defined once, with the same formulas in both themes and only a few scalars that differ. No
  component contains a colour literal, and **no state is made with an opacity**: a disabled control has its own tokens, so
  it stays readable.
- **Contrast is a rule that is checked, not a wish.** Text is at least 4.5:1, a disabled control's text at least 3:1 (WCAG
  exempts disabled controls; the catalog does not), an outline and the focus ring at least 3:1, in the light and in the dark
  theme, in every state (default, hover, focus, busy, disabled).
- **Exceptions are explicit.** A control that is not a catalog component carries `data-ui="custom"` and a
  `data-ui-reason`; today three exist (the inline rename of a heading, the lane chip of a dialog, the statistic tiles of the
  Executions page).
- **Enforced by tests.** `tests/e2e/test_ui_catalog.py` builds every variant in every state in both themes and measures the
  contrast of what the browser paints; and it walks the main pages and dialogs in both themes and fails for a button that
  is neither a catalog component nor a declared exception, or that cannot be read. A new page is added to that list.
- **How to extend.** A new variant is added to the catalog stylesheet with its tokens for both themes, a row in the guide
  and an entry in the test's matrix. A third party uses the catalog's classes and tokens and gets the dark theme, the
  states and the contrast for free.

## 3. Consequences

- A theme problem is fixed once, in a token or in the catalog, and cannot reappear per feature; the tests make a regression
  visible at once.
- Designing a new screen is choosing components. Where the catalog lacks something, the cost is a catalog entry (small,
  reviewed, both themes) rather than a local style.
- A few older one-offs were replaced (the purple "Start processing", the filter buttons of the History, the opacity rules
  of disabled controls); the Stop state of that button is the destructive look from the catalog.
- Not decided: a published, versioned package of the catalog for third parties and a living catalog page (the guide and the
  test matrix are the reference today); components other than buttons are listed but not yet covered by contrast tests.

## 4. Addendum: dialogs are sized by their content

The owner's rule, for every screen overlay: **as large as necessary, as small as possible, but cleanly readable.** A dialog
with one select and three buttons had been about 700 px wide because every dialog took the width of the artifact dialog
(or a width of its own in its own stylesheet).

- **One rule in the one dialog definition** (`.modal__panel` in `modal.css`): the panel is `fit-content`, at least
  `--dialog-min-w` (20 rem), at most `--dialog-cap-w` (40 rem) and never wider than the window minus the gutters; form
  controls inside keep a usable width (16 rem). The widths that dialogs had in their own stylesheets (provider, version,
  artifact fields, retention rules, node settings) are gone.
- **Exceptions are named, with a reason, by one mechanism:** `data-dialog-size` (`wide`, `full`, `artifact`) and
  `data-dialog-reason` on the `<dialog>`, set through the `modal()` macro. `wide` and `full` raise the cap only (the dialog
  still shrinks to its content); `artifact` keeps the artifact dialog's own sizing from its content height, with the rail.
- **The list is a test:** `tests/e2e/test_dialog_sizes.py` fails when a dialog is added to or removed from the declared
  exceptions, when one has no reason, when a dialog without an exception is wider than the cap, when a small dialog (name,
  confirmation) is not small and when a dialog does not fit a 360 or 320 px screen.
- **Declared today** (the owner may change any of them): the artifact dialog (`artifact`), the settings of a node, the guard
  window, the retention rules, the artifact fields and an agent version (`wide`). The node settings are declared `wide` only
  for kinds with two columns; an action's settings (one select) are compact all the same, because `wide` raises the cap and
  does not set a width.

## 5. Addendum 2026-11-24: a window that saves carries its name in its title

The owner's rule: **a window with a Save button (where something is created or edited, not a display-only window)
carries the name of the thing in its title bar as an inline rename; there is no separate Name row.** The title reads
"Kind – NAME" (an en dash between them), the name is `inline-name.js` (click, Enter or Space edits; Enter keeps, Escape
leaves only the field, as everywhere), its maximum length is the server's, and where a thing needs a name an empty one
is refused with a hint under the field instead of being dropped silently. A new thing starts with the name as its
field.

- Applied: the retention rule (ADR-052), the settings of a node (its title), the guard editor (ADR-060 addendum).
- Not yet applied (they keep a Name row until they are changed; the list is the owner's to schedule): the name dialog of
  the Pipelines and Actions pages (*New*, *Rename*), the *New* dialog of the pipeline editor (a new action or pipeline
  from a node), *New agent* and the agent's name dialog (name and description), *Add lane* (lane name), the LLM provider
  dialog, the credential dialog, and *Create artifact* (its title is its name). The artifact fields dialog names many
  fields in rows, not one thing, and is not covered by the rule.

## 6. Addendum 2026-11-24: the rules bind every contributor, and sections are components too

The owner turned the recurring themes of the interface into **binding design decisions for all contributors**, people
and automated tools alike (the rules do not distinguish them and are not an instruction written for one kind of
contributor):

- **Modules, not one-offs.** Every control and every *section* of a window or page is a reusable component with one
  definition. A missing component is added to the catalog first. This extends the catalog from controls (buttons,
  switches, chips) to blocks (a rule list, a form block, a popup of choices) and is the basis for third parties
  and a later community hub, who must find components to reuse instead of building their own.
- **Content-sized windows without endless scrolling.** As wide as necessary, as narrow as possible, but readable; sections
  in a two-column grid when there is room, one column below it; wider windows are named exceptions (§4).
- **Name in the title** for windows that save (§5).
- The reference for what to do is [the UI catalog guide](../../guides/ui-catalog.md) (section *Binding rules for every
  contributor*), and [CONTRIBUTING](../../../.github/CONTRIBUTING.md) names it as a requirement of a contribution.
- Not decided here: a refactoring pass of the existing windows against these rules and the declarative description of
  configuration windows; the owner schedules them (the latter in ADR-062).

## 7. Addendum 2026-11-24: persist on the user's act

Typing in the settings of a node used to save while typing (a multi-line text 800 ms after the last keystroke) and the
save drew the dialog again, which made it flicker and moved the caret. The owner made a rule binding for every contributor:
**no autosave by interval or keystroke; text on leaving the field or Enter; a choice when it changes; never redraw under a
focused field.** For the node dialog this is implemented once in `editor/persist-policy.js` and used by every control of
it, including the agent block's override fields and the input mapping:

- a one-line text saves on `focusout` and Enter; a textarea on `focusout` and Ctrl+Enter; a select, switch, checkbox or
  chip once on `change`/click; never on `input`, never after a delay;
- `InspectorPanel.render` and the agent block draw through `whenFieldFree`: with a text field focused the draw waits until
  the field is left and the saves it caused are done, so a `graph.changed` event or a refetch never moves the caret (a
  field just settled with Enter may be drawn again, and keeps its caret);
- closing the dialog or selecting another node calls `flushDirty()` first, so text typed and not yet left is saved;
- a dirty field shows the existing "Not saved" marker until it is saved.

Not decided here: bringing other windows in line (listed in the [UI catalog](../../guides/ui-catalog.md), rule 5); the
owner runs that conformity review.

## Update (2026-11-26): Markdown in the long texts

The Markdown bar (`markdown-bar.js`) and the Markdown renderer (`markdown.js`) are catalog components ([ADR-077](077-markdown-in-long-texts.md)).

## 8. Addendum 2026-11-28: size and look belong to the component

The rule of §6 (*modules, not one-offs*) covers the **size and look** of a control as well, for every contributor, people and automated
tools alike. A shared control looks the same wherever it is used: a different size is a property of the component (a named option such
as `Checkbox` `size: "md"`, used by every form row), never a selector at the place of use that restyles it (the case that led to this
addendum: the *Required* box of a field was enlarged by a rule of the field rows while *Show on card* used the base size, so the same
checkbox showed two sizes). A change that restyles a shared control at its place of use is sent back; the fix is a size or variant of the
component.

## 9. Addendum 2026-11-28: the header of a window is one row, and a wrapping row does not set the width of a window

*The case:* in the rule editor of the lane settings the way back (*‹ Rules*) stood in the middle of the header, and the window took the whole `wide` cap (64 rem, 1024 px) for a form that is 417 px wide.

- **One row at the right edge.** The header of every `modal` ends in one row (`modal__tools`): the number, the origin button, **a way back**, the close button. The macro always draws the row; code adds a way back only through `addBackButton` of `components/header-tools.js` (`back` has its place in `HEADER_ORDER`, directly left of the close button), never by inserting beside the close button. The lane settings and the retention rules use it.
- **A wrapping row asks for the sum of its items.** A window is sized by its content, and the natural width of a `flex-wrap` row is the sum of its items even when they wrap one under the other. A part that stands in a column (the Format sections of a rule) is a column (`.rs-rule__params:has(> .rs-rule__param--format)`), and prose in a list (the introduction of the rules) wraps at a readable measure (34 rem). The rule editor is now about 490 px wide and the list about 590 px, both far below the cap.
- **List and editor are two sizes.** The window follows each view, as it already follows each tab of the board settings; it does not hold one size across them (that would make the editor as wide as the list).

## 10. Addendum 2026-11-28: the field that is the main content of a window fills its height

*The case:* the artifact dialog is sized once from the content of the saved card (`.modal__panel--fit`), and in edit mode the textarea of the text was meant to fill the window ("the textarea fills the same area", modal.css). It had stopped: the owner's screenshot shows a window of about 1100 px with a body field of 135 px and a blank half below it. The width followed the window, the height did not.

- **Cause.** The rule `.modal__panel--fit .field:has(textarea) { flex: 1 }` and `textarea.field__control { flex: 1 }` come from the first version of the dialog (commit a583021, moved from `apps/backend`). Two later components put a box between the field and its textarea: the Markdown bar (ef2e77a, 2026-11-26) added a preview and a bar after the textarea, and the copy button (b836991, 2026-11-27) wrapped the textarea in a `.copy-host` (`display: block`, `flex: 0 1 auto`). From then on the textarea was no longer a child of the flex column: its `flex: 1` had nothing to grow in, and only the empty `.field` around it grew. No test measured the height of the field, so nothing failed.
- **A field declares that it fills.** A field of a form window says `fill: true` (templates/components/form_modal.html, `field--fill`); the rule is a declaration, not a guess by `:has(textarea)`. Only the text of a card declares it. Every other field keeps its own height: the comment box, the prompts, the answer of a question stay as they are.
- **The chain is part of the rule.** `.field--fill` (a column that takes the room) > `.copy-host` (a column that takes the room) > the textarea; the preview takes the same room with a scrollbar of its own while the field is hidden, and the field's gap with it, so the text does not jump when the preview is switched on. The Markdown bar and its hint stay directly below. A window too small for the minimum (12 rem for the block) scrolls its body as before.
- **Tests read numbers.** `tests/e2e/test_dialog_fill.py`: at 700, 900 and 1200 px the bottom of the bar below the field is at most 40 px above the footer; the field is taller at 1200 than at 700 by at least 250 px; a short card does not make the window taller; the preview has the height of the field and scrolls by itself; the rail open or closed changes nothing; a long text scrolls inside the field and the caret stays in view; the comment box has the same small height at every window height. Without the fix nine of them fail.

