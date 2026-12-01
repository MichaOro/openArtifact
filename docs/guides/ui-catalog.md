# The UI catalog

Every control of the interface comes from one catalog with one definition ([ADR-059](../architecture/adr/059-one-catalog-of-ui-building-blocks.md)).
You pick a component; you do not style a button. This page is the reference for contributors and for anyone who extends
the application (a node kind, a page, later a community add-on): use these classes and tokens and you get the light and the
dark theme, every state and the contrast rules without writing any CSS for them.

## Binding rules for every contributor

These rules bind **everyone who changes the interface**, whether a person, a script or an automated tool; the document
does not tell them apart. They are the owner's design decisions ([ADR-059](../architecture/adr/059-one-catalog-of-ui-building-blocks.md) §6),
not suggestions, and a change that breaks one is sent back.

1. **Build modules, not one-offs.** A control (button, switch, chip, menu entry) *and* a section of a window or page (a
   list of rules, a form block, a popup of choices, a header with its actions) is a **reusable component**: one
   definition, used wherever it is needed. If the component you need does not exist, add it to the catalog first and use
   it from there; never write markup or CSS for one feature that another could have used.
   **This includes size and look:** they belong to the component (an option such as `Checkbox` `size: "md"`), never to the
   place that uses it. A selector like `.some-window .some-row input.check { width: … }` that makes one use of a shared control
   look different is a violation of this rule: change the component (or add a size to it) so that every use stays the same.
2. **Windows are sized by their content.** As wide as necessary, as narrow as possible, but cleanly readable. A window
   does not grow into an endless page to scroll: when there is room its sections sit side by side in a two-column grid,
   and it falls back to one column on a narrow screen. A window that is wider than the default is a named exception.
   The natural width of a wrapping row is the sum of its items, so parts that stand one under the other are a column,
   and prose in a window wraps at a readable measure (ADR-059 add. 9). The right edge of every window header is one row
   (`modal__tools`): a way back is added with `addBackButton` and stands directly left of the close button.
   The field that is the main content of a window sized by its height (the text of a card) declares `fill: true` in the form's
   field list and takes all the height the window leaves, its Markdown bar right below it; no other field grows with the window
   (ADR-059 add. 10).
3. **A window that saves carries its name in its title** (rule 6 below), and its configuration is described as data where
   a description exists (node kinds, ADR-054), so that one renderer lays it out.
   **Every window and every overlay that asks for something is a form manifest** ([ADR-065](../architecture/adr/065-every-window-is-a-form-manifest.md)):
   a YAML file in `ui/forms/`, drawn by `FormView`, with the layout handle so the owner can arrange it himself. A hand-built
   window is only allowed as a named exception with a reason (a question, a display-only window, a picker; the list is in
   `tests/test_window_rule.py`); an existing one is moved when it is touched. Never build the fields of a window by hand.
4. **Colours, states and texts follow the catalog:** tokens only, the states and contrast rules below, the text rule of
   a node. Every new component is covered by the catalog tests in both themes.
5. **Persist on the user's act** (ADR-059 §7): no autosave by interval or keystroke; text on leaving the field or Enter;
   a choice when it changes; never redraw under a focused field. In detail, for the node dialog: a one-line text saves
   on focusout and Enter, a textarea on focusout and Ctrl+Enter (Enter is a new line), a select, switch, checkbox or chip
   once at the moment it changes; there is no save on an `input` event, no debounce timer, no interval. While a text
   field has the focus nothing in its dialog is drawn again (a draw caused by an event waits until the field is left,
   `whenFieldFree`), so the caret and the selection never move. Closing the dialog (X, Escape, backdrop) or switching
   the node saves every field with unsaved text first (`flushDirty`); a field with unsaved text shows the "Not saved"
   marker. The policy is one module, `static/js/editor/persist-policy.js` (pure rules `persistsOn`, `isTextEditing`,
   unit tested); a control of a node dialog uses `bindPersist` / `persistText` and never listens to these events itself.
   **Windows known not to follow the rule yet** (seen, not changed; the owner decides when they are brought in line):
   the executions filter bar (`executions/filter-bar.js`, a filter applied by a keystroke timer, nothing is saved), the
   previews of the guard editor and of the retention dialog (a debounced request per keystroke, nothing is saved), the
   artifact field rail of the task window (`tasks/field-rail.js`, saves on `change`, has no "Not saved" marker and no
   flush on closing), and the forms with their own Save button (providers, credentials, the run limits in the Execution tab of Settings > Personal, the agent editor)
   which keep their form state until Save and are outside this rule.
6. **Navigation entries go through `NavigationRegistry`.** No hardcoded `<a href="/settings/...">` in templates,
   no manual `active_nav` strings in routes. Every page registers its entry via
   `registry.register(NavLinkEntry(...))` (see [ADR-066](../architecture/adr/066-modular-navigation.md)).
   A test enforces this (`tests/test_navigation_modularity.py`).
7. **Flexible icon lists have one rule:** fixed order, only the active entries are shown, never a gap, right-anchored and growing to the left, one hover (see *Flexible icon lists* below).
8. **No fill on a bar over the page.** The page is a gradient, so every fill (the flat page colour, a glass fill) shows as a tinted strip. A bar that lies
   over the page (the pager of the management pages) has no background at all and does not stick, so nothing runs under it; a sticky bar is allowed only where it
   sits on a surface that has glass, and then it takes `--surface-glass` ([ADR-069](../architecture/adr/069-management-pages.md) §14).

## Rules

1. **Use a catalog component.** A `<button>` carries `button`, `icon-button`, `chip-button`, `ge-switch` (an on/off
   switch, `switch.js`), `task-tab`, `nav-link`, `menu__item`, `popover__option`, `info-tip`, `layout-handle`, `lw-grip` or `ge-state`. The rare exception carries `data-ui="custom"` and `data-ui-reason="why"`.
2. **No colour in a component.** Colours come from the tokens in `static/css/tokens.css` (`var(--color-text-primary)`,
   `var(--btn-outline-border)` ...), never from a literal. Both themes define the tokens; a component that only uses them
   works in both.
3. **No opacity for a state.** A disabled, busy or inactive control gets its look from tokens, so it stays readable. Do not
   write `opacity: 0.5` on a control.
4. **A new variant goes into the catalog**, not into the feature: add it to `static/css/forms.css` with tokens for both
   themes, a row in the table below and an entry in the matrix of `tests/e2e/test_ui_catalog.py`.
5. **Destructive controls** (delete, discard, clear) add `is-danger` to the catalog component; the solid `button--danger`
   is only for the confirming button of a dialog.
6. **A window that saves carries the name in its title.** A window with a Save button (where something is created or
   edited, not a display-only window) shows "Kind – NAME" in its title bar with the name as an inline rename
   (`inline-name.js`); there is no separate Name row. A thing that needs a name refuses an empty one with a hint under
   the field. Examples: the retention rule, the guard editor. The windows that do not follow it yet are listed in
   [ADR-059](../architecture/adr/059-one-catalog-of-ui-building-blocks.md) §5.

## Buttons

| Component | Class | Use it for |
|---|---|---|
| Primary | `button button--primary` | The one main action of a place: *Edit*, *Comment*, *Save*, *+ Add lane*. |
| Secondary (outlined) | `button button--ghost` | Every other action: *Close*, *Cancel*, *Start processing*, *Retention*. |
| Danger, solid | `button button--danger` | Only the confirming button of a destructive dialog. |
| Danger, outlined | `button button--ghost is-danger` | A visible destructive action in a toolbar: *Clear finished*. |
| Icon only | `icon-button` (small: `icon-button icon-button--sm`) | A command with an icon and no text. It needs an accessible name: `aria-label` (or a visible tooltip name). |
| Layout handle | `layout-handle` | The pill with nine dots on the top edge of a manifest window (ADR-063): `--layout-accent`, `--layout-accent-hover`, `--layout-on-accent` (a colour family of its own, so it is never taken for a "..." menu). 24 px high, the global focus ring. Its menu is `menu menu--layout`. |
| Layout grip | `lw-grip` | The grip of a section or a field in the arrange view: icon only, coloured `--layout-accent-hover` (5.8:1 on the card), a quiet fill on hover, moves with the pointer or the arrow keys. |
| Card number icon | `card-id-icon` (`components/card-id-icon.js`, `card-id-model.js`) | A small card with its number in the strip of a collapsed lane (ADR-115): ONE width for three digits, the lines of the lane's highest number (groups of three digits from the right), the `#` in the first column and the digits right-aligned; a click opens the card, the tooltip is `#12 Title`. The icons are dragged to reorder the cards of the lane (card #222): the same drag code as the cards (`tasks/dnd.js`), the order of the icons is the order of the cards, a sorted lane and pinned cards follow the rules of the expanded lane; Alt+arrows move a focused icon. While ANY card is dragged (card #223) the ghost at the pointer is this icon over a collapsed lane and the card's clone over an expanded one (`tasks/dnd.js`: the new shape fades in, the old one out, `.task-card--ghost` / `--ghost-out` in `components.css`; reduced motion switches without a fade), and the gap in a collapsed lane is the faded icon in its strip, so the icon takes its size and look only from this component. |
| Status chip as a trigger | `ge-state` | The mark "Draft" / "v3 published" in the toolbar of the pipeline and action editor (`editor/publication-control.js`, ADR-070 addendum): no chrome of its own, the status chip (tinted pill) and a small arrow; it is a button only while there is something to publish or discard, and opens the popup `pub-popover` (a `popover` with `button--primary` Publish and `button--ghost` Discard draft, an inline `field__error` for a refusal). Hover and open darken the chip; the focus ring is the global one. The guard window uses the same control (ADR-081): it takes the calls (`calls`), the words that differ (`texts`), the element the popup sits in (`popupParent`: a modal window hides what is outside it) and an async `beforeAct` that saves the form first. |
| Icon only, quiet | `icon-button icon-button--quiet icon-button--xs` | An icon with no frame and no fill (24 px hit area, a quiet fill on hover and the global focus ring): the guard shield on a card, a stage header and next to the canvas "+". Needs an accessible name. Colours: `--btn-quiet-text`, `--btn-quiet-text-hover`. |
| Icon only, destructive | `icon-button is-danger` | A delete icon: it turns red on hover and focus. |
| Chip (toggle) | `chip-button` with `aria-pressed="true|false"` | A filter or a switch among a few: *All / Comments / Executions / Changes*. |
| An on/off entry of a rail (Pin card) | a `nav-link` with `aria-pressed` (`NavActionEntry(..., toggle=True)` in `web/navigation.py` draws the attribute, the page sets it): pressed is tinted and framed in the accent colour by `.nav-link[aria-pressed="true"]` in `components.css`, the look of the chip toggle below, never a style per entry ([ADR-114](../architecture/adr/114-nested-references-suggestions-and-artifact-navigation.md) section 4) |
| Chip (small action) | `chip-button` without `aria-pressed` | A compact action in a tight place. |
| Flag (mark) | `history-flag` (`components/run-flag.js`: `drawRunFlag`) | A small tinted pill that marks a row: *Dry run* / *Testlauf* next to the execution number in the history (ADR-086), or *Observed* / *Beobachtet* (its own tint, `data-kind="observed"`) for a run of an observed pipeline (ADR-088), which says only that; hidden unless the execution is a dry run or observed. |

Sizes: the default is 2.5 rem high; `button--sm` (and every `.action-row`) is 2 rem. `button--md` brings one button back to
the full size inside a compact container.

```html
<button type="button" class="button button--primary">Save</button>
<button type="button" class="button button--ghost">Close</button>
<button type="button" class="button button--ghost button--sm is-danger">Clear finished</button>
<button type="button" class="icon-button" aria-label="Board options"><!-- icon --></button>
<div role="group" aria-label="Show">
  <button type="button" class="chip-button" aria-pressed="true">All</button>
  <button type="button" class="chip-button" aria-pressed="false">Comments</button>
</div>
```

In a script, the same classes: `button.className = "button button--ghost"`. An icon comes from `icon("name")` in
`static/js/components/icons.js`.

### States

| State | How it is set | Look |
|---|---|---|
| Hover | the pointer | the outlined variants get the tinted fill and the stronger border; the primary gets its hover tone |
| Focus | keyboard focus (`:focus-visible`) | a 2 px ring in the accent colour, 2 px away (global, `base.css`) |
| Busy | `aria-busy="true"` | the cursor shows progress; show a `.spinner` inside (see `forms.css`) |
| Disabled | `disabled` (or `aria-disabled="true"` when it must stay focusable) | one look for every variant: a quiet fill, a visible outline, dimmer but readable text; no hover |

### Contrast rules (checked by a test, light and dark, every state)

| What | Minimum |
|---|---|
| Text of a control | 4.5 : 1 |
| Text of a disabled control | 3 : 1 (stricter than WCAG, which exempts disabled controls) |
| The outline of an outlined variant, and the focus ring | 3 : 1 |

The tokens (all in `tokens.css`; the same formulas in both themes):

| Token | Meaning |
|---|---|
| `--button-primary-bg`, `--button-primary-hover-bg`, `--button-primary-text` | The filled primary button: purple with light text in the light theme, a light lavender with dark text in the dark one |
| `--btn-outline-text`, `--btn-outline-bg`, `--btn-outline-bg-hover` | The outlined variants |
| `--btn-outline-border`, `--btn-outline-border-hover` | Their outline (3 : 1 against the card) |
| `--btn-danger-border` | The outline of the outlined danger variant |
| `--btn-disabled-bg`, `--btn-disabled-text`, `--btn-disabled-border` | The one disabled look |
| `--btn-chip-on-bg` | A pressed chip |
| `--color-pulse` | The highlight of a place the user was taken to (a comment that is jumped to): the accent in the light theme, the sand tone in the dark one |

## Other components that exist

Use these instead of building a new one. They live in `static/js/components/` unless stated.

| Need | Use |
|---|---|
| The card of a node in the graph editor | `.ge-node` keyed by `data-behaviour`, coloured by the manifest's `ui.color` (a `--node-<color>` token), icon inline before the text column: no rule per kind, see [extending](extending.md#the-card-the-colour-and-what-a-node-leaves-behind) |
| The Workbench of a card ([ADR-123](../architecture/adr/123-the-workbench-of-a-card.md)): the rail's storage entry (`web/navigation.py` `NavActionEntry("workbench", "folder")`, `data-card-action="workbench"`) opens a read-only window with ONE table of the files, each execution a folding group row (toggle with `aria-expanded`, the shared `history-chip` status badge, number, date, `N files · size`; the newest open, the others folded, the choice kept while the window is open) over its files as folders and files, the counts in the footer, and the text of the picked file as plain text, a download and the note that the content is untrusted | `tasks/workbench-view.js` (`WorkbenchView`) with the pure `tasks/workbench-model.js` (`treeOf`, `sizeText`, `summaryOf`, `totalsOf`, `isExpanded`) and `templates/components/workbench_modal.html`; the window is a named exception of the window rule (display only) and of the dialog sizes (*wide*: a tree and a text side by side); the icon `folder` is in `icons.html` |
| A dialog | `modal.js` with `templates/components/modal.html`; a question: `confirm-dialog.js`; input fields: `form-dialog.js`; a dialog that runs a request: `action-dialog.js` |
| A tab list | `tabs.js` (`.task-tabs` / `.task-tab`); a tab with `disabled` is a place held for what is not built (greyed, skipped by the keys). The window of a Trigger uses it for *Inputs* and *Dry run* (`InspectorBlocks.triggerTabs`, ADR-086 addendum); the tab chosen is kept by the editor, not in the address, because the window is not an address. The window of every node that leaves a result uses it for *Settings* and *Mock* (`InspectorBlocks.mockTabs`, ADR-087); a pencil beside the close button and the pin on the card open the Mock tab |
| A list of cards to choose one from | `combobox.js` (the test card of the Dry run tab: options by number and title, the lane as the description; `editor/dry-run-panel.js`) |
| How the page addresses a lane ([ADR-090](../architecture/adr/090-lane-ids-and-names.md) addendum 2) | The lane's **id** (a uuid): `data-lane="<id>"` on the lane section (`components/lane.html`), `data-lane-id` on its add button and on the lane picker's options, the key of `Board.lanes` and of every `status`/`lane` argument in `tasks/*.js` (the name `status` there is the lane's id, kept to avoid renaming hundreds of places), and the path `/api/lanes/{id}`. A card is placed by its `lane_id`; the storage key (`status` of a card) is not read by the page. The id is never shown as text; the title is |
| The search of the board: a field with a clear button and a status line, left of *Add lane*; the cards that do not match are hidden, the lane badges read `3/16`, a lane without a match says so | `tasks/board-search.js` (the field, `?q=` in the address, `/` and Escape), `tasks/board-search-model.js` (title and number only, case and accents ignored), `Board.setFilter` / `keepVisible` (`tasks/board.js`); the field is the `mg-search` look of the management pages (ADR-091) |
| What a lane header shows, and its icons: the *Lane header* area of the settings (the board's default there, a lane's own choice in its settings: one stacked row per element of `ELEMENTS` with a small select, the board's with *Show* and *Hide*, the lane's own with *Board settings (shown\|hidden)*, *Show* and *Hide*; the same pattern as the sorting), and the header's icon row as ONE flexible list | `tasks/header-pane.js`, `tasks/lane-header-model.js` (the elements, what a lane resolves, the body of a save), `tasks/lane-header.js` (`LANE_TOOLS`, a variant of `components/icon-list.js`: count, sort mark, Add, collapse arrow, menu; fixed order, only an active entry drawn, no gap, anchored at the right; with too little room ALL the configured entries go into the one popup of the `grid` fold icon, `fitMode` in the model), `Board.setHeaderConfig` (ADR-115) |
| The handle strip of the lanes (reorganize mode): a pill handle above every lane, centred, while the board's menu mode *Reorganize lanes* is on; the lanes slide down by one strip (2.5 rem) and come back when it ends | `tasks/lane-order.js` (the mode, the save, the focus and the announcement), `tasks/lane-order-model.js` (move by one, clamp), `Sortable` with `axis: "x"` and `scroller` (`components/sortable.js`), `Board.setReordering` / `laneOrder` and the `.board--reorder`, `.lane__grip` rules (ADR-092) |
| A row of an execution list | `history-row-template` (`components/history_row_template.html`) filled by `HistoryList` (`tasks/history-list.js`): the artifact's History tab and the dry runs in the Trigger window's Dry run tab (no bin there) |
| The lists in the data of a step: a folded block per list, "items: 8 items", the items numbered from 1, each cut at 200 characters (card 237, ADR-120 addendum 1) | `tasks/list-model.js` (`listFields`, `itemText`, no DOM) and `fillLists` in `tasks/history-step.js`; the slot `data-step-lists` of `history-step-template`. A list in a new view of a step uses this, not a second drawing |
| The three entries of a list in the reference menu (the whole list, `.length`, the first item `.0`) and the line "Content from outside" under it | `editor/reference-completion.js` (`listEntries`, `candidatesFor`) and `editor/reference-suggest.js`; a new kind that leaves a list declares it by the manifest key `result_lists`, a new kind of outside content is added to `OUTSIDE_KINDS` |
| The status bar in the corner of the editor's canvas: the eye of the observe mode, the shield of the guards and the "+" in a fixed order, an entry only while it is active | `status-bar.js` (a variant of `icon-list.js`: entries with a key, an order and `visible`; the arrangement is `icon-list-model.js`), the popup of an entry is `status-popup.js` (title, facts, note, buttons); the icons `eye` (observing) and `hand` (starts refused) |
| The small icons in the top right corner of a node card: the mock pin and the shield of the guards | `card-icons.js` (`placeCardIcon(card, key, order, element)`; the places are `CARD_ORDER`, a variant of `icon-list.js`, the arrangement is `icon-list-model.js`); the look is the quiet icon button (`icon-button--quiet icon-button--xs`) with its hover | 
| The Back button of the execution page | `execution/back-link.js` (`?from=board`, `executions`, `card:<n>`, `action:<slug>`, `pipeline:<slug>`: a whitelist, never an address); a link to an execution adds it with `withOrigin` (ADR-089) |
| The copy button of a long text: a quiet 24 px icon button in the top right corner of the text block, so a long output, a prompt or the body of a card is copied whole without scrolling | `copy-button.js` (`attachCopy(block, getText?, {always?})` wraps the block in a `.copy-host`; `copyText(text)` is the one place that writes to the clipboard: the Clipboard API, then a hidden field and the copy command, else a plain message); the rules are `copy-model.js` (`shouldOffer`, `blockText`). Used for: the Output and Data blocks of a step (History tab and flow panel), the blocks of an agent step (prompts, answer), the body of a card (read view and field; the title has no copy button, the owner removed it), the prompt fields of the agent page, every multi-line setting of a node window (prompt override, body, code) and the Output and Data of the Mock tab |
| Optional items of a form behind "+ Add" | the Add button with the shared menu (`action-menu.js`), the items in a list of the model (`OPTIONAL_ITEMS` in `editor/dry-run-model.js`), each with a remove control (the test card of the Dry run tab) |
| A page that manages definitions (list of cards or rows, toolbar, detail panel with tabs) | `management-page.js` (`ManagementPage`, `chip`, `make`), styled by `management.css` (`.mg-*`); see "Management pages" below |
| A long list that hides its middle (the versions of an agent: the newest two and the first stay behind "Show more versions (N)", a dotted vertical line through the button; the hidden ones open and close, `aria-expanded`) | `fold-list.js` (`foldEntries` for the entries, `foldSeparator` for the button), styled by `.fold-separator` in `components.css` |
| A small select (a row of settings with a label beside it: the *Lane header* pane) | `select.field__control.field__control--sm` (`forms.css`): the shared select in a smaller size (less padding, 0.8125rem text, as wide as its longest choice); no restyling at the place of use |
| A select whose text is never cut (as wide as its longest choice, also in a grid column or a narrow window) | `select-fit.js` (`fitSelect(select, {extra})` sets `--select-min` for `select.field__control[data-fit]`; `fitColumn(table, "--name", selects)` makes a column of selects as wide as the widest) |
| A row of controls in a table that must stay readable when the table is narrow (the inputs of an agent) | **Field group**: `.field-group` on the table (it is its own container: the rows break by the width of the table, not of the window), `.field-group__head` and `.field-group__row` (columns in `--fg-cols`), `.field-group__wide` (takes a whole line when paired: a description), `.field-group__end` (a menu), `.field-group--long` for seven or more elements (breaks earlier). Wide: one line; narrower: pairs (2, 2, 2: two columns, the head goes); narrowest: one column. Defined in `forms.css`; use it for any table of rows with several controls |
| The small picture of a pipeline or an action | `graph-preview.js` (`GraphPreview`; `lazyPreview` is in quarantine) with the layout in `preview-layout.js` (`sceneOfGraph`, `layoutScene`: layers from the connections, a frame per stage, every connection drawn once) |
| A long text in a panel (a prompt): its first lines, "Show more", "Copy" | `clamped-text.js` (`new ClampedText({ text, lines, label, empty })`, `.element`); `textContent` only, the frame is `.ct__box`, tokens only |
| A long text field that takes Markdown (the text of an artifact, a comment, a prompt): heading, bold, italic, strikethrough, bullet and numbered list, quote, code, code block, link, Preview | `markdown-bar.js` (`new MarkdownBar(textarea, { hint, renderText })`; the bar sits after the field, `.md-bar`, its buttons are 28 px so the bar is two lines high; `reset()` returns to the field; **the link popup** `.md-link-popup` is part of it: Text and Address, Enter inserts, Escape closes it only, the place is worked out from the popup's own origin because a dialog's blurred backdrop frames fixed children); what its buttons do is `markdown-edit.js` (`toggleWrap`, `toggleList`, `toggleOrdered`, `toggleQuote`, `cycleHeading`, `toggleCodeBlock`, `findLink`, `normalizeAddress`, `linkEdit`, pure); the edit goes through `insertText` so undo works; buttons are `icon-button`s, the Preview is a `switch`; no table and no image button; ADR-077 and its Addendum 1 |
| A long text that is read (a card's text, a comment) | `markdown.js` (`renderMarkdown(text, { renderText, renderLiteral, lists, plain })`: headings, `p`, `strong`/`em`/`del`, `code`, `pre` with a language caption, `blockquote`, `ul`/`ol`/`li`, `table` in a scrolling `.md-table`, `hr`, safe links `a.md-link`, built from text nodes, never `innerHTML`; `safeHref` decides what may be a link; `plain: true` gives the lines of a text without blocks and anchors); with references and marks `renderBody` in `tasks/references.js` (`renderText` makes `#12` links, `renderLiteral` draws code and the words of a link as text with the marks only); `new ClampedText({ markdown: true })` for a panel (cut by the height of its lines); a prompt is shown as written, without it; the look is `.md-bar`, `.md-link-popup`, `.md-preview` and the rules of the readers in `components.css` |
| Short labels typed as one line | the form widget `tags` (`form-widgets.js`): a list in the values |
| A menu of commands | `action-menu.js` (`menu__item`) |
| A list to pick from, placed next to its trigger | `lane-picker.js` and `popover.js` (`popover__option`) |
| A short message above a page | `alert-bar.js` with `templates/components/alert.html`; `show(message, { tone: "info" })` is the calm look for news that is not an error (what a change did beyond the node); it floats above an open window (popover layer), because a window's backdrop would cover the bar |
| An explanation of a field | `info-tip.js` (the (i) that opens a tooltip) |
| A longer read-me for one field (how to write the Code node's script) | `help-overlay.js` (`helpDocButton(doc, { label })`, `openHelpDoc(doc)`; the (i) is a real button with `aria-label` "Show help for {field}" and `aria-haspopup="dialog"`, a click, Enter or Space opens the one `#help-modal` of the page: a native dialog, so the focus goes to Close, Escape closes only it and the focus returns to the (i)); the content is a manifest `help_doc` (see extending.md), drawn by `drawDoc` (headings, limited Markdown, code example, lists the application fills in); the pure reading is `help-doc-model.js`; `field()` of `editor/field.js` takes `helpDoc`, a field without one keeps its tooltip |
| What an action does (a button that is already there) | `attachTip(button, text)` of `info-tip.js`: the same tooltip on hover and keyboard focus, `aria-describedby`; no help line under the button |
| An on/off setting | `switch.js` |
| A tick box (Required, an on/off choice with a label) | `checkbox.js` (`new Checkbox({ label, checked, disabled, labelHidden, ariaLabel, onChange })`, `.element`, `.checked`): a native input drawn as a purple filled square with a tick, a soft border when unchecked; `DangerCheckbox` is the specialisation (`static variant`, class `ck--danger`) like `ge-switch--danger`. A bare `<input class="check">` takes the same look where a component is not needed (selection boxes, provider forms). Filter chips stay native toggles |
| The ⋮ menu of a row | `ActionMenu` (`action-menu.js`: items `{label, icon, onSelect, danger}`, `role=menu`) opened by a `.sf__more` button, as in `schema-fields.js` (*Add description*, *Add default value*, *Delete*) |
| The emergency stop and its banner (ADR-076) | `stop-switch.js` (`new StopSwitch(root, confirm, { onChanged, onError })`: the label `STOP` and the switch in its red form `.ge-switch--danger`; off it is the neutral switch, on it takes the red of the trash button; switching on asks in the page's confirm dialog and names the executions it aborts, off asks nothing), `stop-state.js` (the one copy of the state per page: `subscribeStop`, `loadStop`, `setStop`, `followStop`), `stop-banner.js` (the banner at the top centre of every page, `[data-stop-banner]` in `base.html`) |
| The limit of parallel executions ([ADR-100](../architecture/adr/100-limit-of-parallel-executions.md)) | the `optional-number` widget of the Personal form (`max_parallel_executions`, Execution section of the General tab: a switch, the number 1 to 999 while it is on); a refused start (`409` `parallel_limit`) is shown in the server's words by `tasks/processing.js` and `editor/dry-run-model.js` `startErrorText` |
| A length of time (a wait, a timeout) | `duration-input.js` (`new DurationInput({ milliseconds, onCommit })`, `.element`, `.milliseconds`): a number and a unit (ms, sec, min), kept as milliseconds; the largest unit that divides the value evenly is shown (`duration-model.js`: 3467 ms stays, 90000 ms is 90 sec). Never ask for seconds as a bare number when a person has to convert; see [the setting row](#the-setting-row) |
| A flat list of fields as a schema ([ADR-080](../architecture/adr/080-hand-over-tool.md)) | `schema-fields.js` (`new SchemaFields({ fields, types, limits, max, label, extra, showRequired, decorate, onInput, onSettle })`, `.element`, `.value()`, `.problem()`): one row per field on a grid (handle, name and bin, type and *Required*, description, the values of a choice); the rules are `schema-fields-model.js`, the server's `graph/field_schema.py`. It knows nothing of the node that holds it: the `fields` setting type is `FieldsControl` in `editor/setting-controls.js`, and whatever lets a model answer in a shape mounts the same component (the Hand Over Tool and, in the agent's page and as the node setting `answer_format`, the answer format of an agent, [ADR-085](../architecture/adr/085-answer-format-of-an-agent.md)). `extra` (`"default"` or `"value"`) adds one more text to each row: the default of an input, the value of an output ([ADR-083](../architecture/adr/083-inputs-and-outputs-of-actions.md)); `wide: true` draws one row per field under column heads (the Trigger, Output and Complete windows; `rowPlan` in the model plans the columns), without the text meant for a model, and falls back to the stacked rows below 44 rem (container query); the rows of what a node gives to the inputs it runs are `MappingControl` (`mapping` setting) |
| A size (an output limit) | `size-input.js` (`new SizeInput({ bytes, onCommit })`, `.element`, `.bytes`): a number and a unit (B, KiB, MiB), kept as bytes; the largest unit that divides the value evenly is shown (`size-model.js`: 1500 B stays, 65536 B is 64 KiB); the twin of the duration input ([ADR-075](../architecture/adr/075-execute-command-node.md)) |
| A removable setting in a node's window | the **setting row** (`field(label, control, { end: bin })` in `editor/field.js`, `.field__line`): label, control, bin, never overlapping; see [the setting row](#the-setting-row) |
| The legend under text that marks resolved references | `resolved-legend.js` (`new ResolvedLegend()`, `.element` after the text, `.show(visible)`); a closed disclosure with the colour swatch `--color-resolved-ref-bg` (`.resolved-legend__mark`) and the words, no `innerHTML`, no glyph in the text; the marked text itself is `<mark class="resolved-ref">` (`renderResolvedBody` in `tasks/references.js`), shown only while the personal setting *Mark resolved references* is on |
| The add menu of the editor, under the "+" or at a point | `add-menu.js`; `openFrom(point, {types, header, emptyText, onPick})` opens the same menu at the pointer for a line released on the canvas (anchored mode: `is-anchored`, a header line `ge-add__from`, only the given kinds), glue and plan in `connect-menu.js` and `connect-plan.js` |
| Choose one of many by typing | `combobox.js` (a field with a list under it; typing narrows it by name, then by description and keywords; `freeText: true` also takes text that is no choice; arrow keys, Enter, Escape closes only the list; the list is a popup so a dialog does not clip it; ARIA combobox with `aria-activedescendant`; the pure part is `combobox-model.js`) |
| The number of a card, with what it points at | `card-ref.js` (`new CardReference()`, `.element` under the field, `.show(text)`: "#12 · Title", an archived card with the chip, "No card with the number 12" in the error tone, a ${...} reference "Resolved when the pipeline runs" without a lookup; the pure part is `card-ref-model.js`; the field *Card number* of the Artifact node and *Set parent* use it, ADR-111 add. 1) |
| The form of a configuration window | `form-view.js` draws a form manifest (`ui/forms/*.yaml`, ADR-062): sections in a two-column grid (one column on a narrow window), help in a tooltip, `advanced` fields folded, errors per field; the widgets are `form-widgets.js` (`registerWidget`), the layout rules are `form-plan.js` |
| A number with a default, and a limit that is off by default | the form widgets `limit` (the field shows the default as its value, typing it back stores nothing, "Reset to default" while another number is stored) and `optional-number` (a switch, and once it is on the number with its unit), `form-widgets.js`; the pure rules are `limit-model.js` (`context.defaults` and `context.on_values` give the numbers; ADR-084 addendum 1) |
| The accordion of a card with children (Grouped board view) | `board.js` (`#renderGroup`): the `[data-group]` block of the card template, a toggle button with `aria-expanded` and the number of children, a list of long rows (`components/long-row.js`: the title and, at the right, the number on the first line; the lane with its dot `data-lane-hue` and the state of the run under them), a fixed height that scrolls itself; the rules are `grouping-model.js` (ADR-095); its last row `+N archived` (a quiet dashed long row, `.long-row--muted`) opens the window `#children-overlay-modal` with all the children (`children-overlay.js`, ADR-095 add.4: the children on the board and the archived ones in two blocks; the expand control in the head row of the accordion, `data-group-expand`, an entry of the icon list `GROUP_TOOLS`, opens it too and shows only while the accordion is open and its list, three rows high, scrolls), and the archived card opens in the archive with *Back to board* (`data-modal-origin` of the modal macro, `ArtifactDialog.setOrigin`); the list spans the whole card and its rows have a quiet outline (`long-row--bordered`, ADR-095 add.3) |
| Up and down arrow buttons for an entry (kept on purpose, no audit or clean-up removes it: [ADR-097](../architecture/adr/097-card-state.md) addition 3) | `move-buttons.js` (`moveButtons({name, onMove, index, last})` builds the two icon buttons with the labels `common.move_up` / `common.move_down` and calls `onMove(-1)` / `onMove(1)`; used by the *Then* rows of a card rule ([ADR-071](../architecture/adr/071-card-rules.md) addendum 8); the touch operation of card #94 is meant to use it instead of the grip too) |
| One choice of a few, all shown at once (*Add / Remove / Keep* of a label, *All other labels: Keep / Remove*) | `radio-group.js` (`new RadioGroup({legend, options: [{value, label}], value, inline, onChange})`, `.element`, `.value`: a `role="radiogroup"` named by its legend with the native radio buttons in their labels; `inline` puts the legend left of the options in one row; the look is `.rg` in `components.css`) |
| The card labels: the rail's field with its picker, the chips and the settings area ([ADR-098](../architecture/adr/098-card-labels.md)) | the `[data-card-field="labels"]` of the artifact window's rail (`artifact-dialog.js` `showLabels`) opens `label-picker.js`, a popover with one checkable option per label that stays open; the chips `.task-card__tags .card-tag` (`board.js` `#renderChips`, the pure part `card-chips.js`: the status and the labels whose *Show on card* is on are **one collection sorted alphabetically by text**, the first three and a dashed `+k` that counts only these; each chip has `data-chip-kind`; the rule marks `.task-card__labels` stay apart after it); the area is the third tab of the board settings (`card-rules-dialog.js`, `labels-pane.js`): a grip (`sortable.js`), inline-renamed names, a tone select, a *Show on card* checkbox, the number of cards, a bin that is greyed while a rule asks for the label and asks in the row first while cards carry it; the rule condition *Label has …* is offered by the rule builder (`card-rules-schema.js`) |
| The search row of a list picker, used by the *Parent* field ([ADR-091](../architecture/adr/091-board-search.md) addendum) | `components/lane-picker.js` takes `search` (placeholder, empty text, `parse`, `matches`); the rows scroll in `.popover__list` under the caption and the field (`.popover--search`); the matching and the choices are `tasks/parent-picker-model.js` (the board search's `parseQuery`/`matches`); *No parent* is `sticky`, Enter takes the only match, Escape clears then closes |
| The card state: the rail's field, the chip and the settings area ([ADR-097](../architecture/adr/097-card-state.md)) | the `[data-card-field="state"]` of the artifact window's rail (between Lane and Parent) (`artifact-dialog.js` `showState`, a click picks with the lane picker); the status chip only for a value whose *Show on card* is on, as one chip of the card's single chip collection (see the card labels row); the area is a tab of the board settings next to *Rules* (`card-rules-dialog.js`, `states-pane.js`): a grip (`sortable.js`), inline-renamed title and names, a tone select, a *Show on card* checkbox, *Default*, a bin greyed with the reason; each change is sent at once |
| A colour of one's own (hex text and the browser's picker, with a hint for a bad colour or a low contrast) | `colour-field.js` (`new ColourField({ value, label, hint, onChange, against, labelClass, hideLabel })`, `.element`, `.setValue`) with the pure `colour-model.js` (`normaliseHex`, `contrast`, `inkOn`); its size and look are `.cf` ([ADR-071](../architecture/adr/071-card-rules.md) addendum 5). Used by *Colour the card* (tone *Custom colour*) and *Format the card* |
| The colour of a status value or a label (tone select with *Custom colour*, the colour field under it) | `tasks/tone-choice.js` (`toneChoice({ tone, hex, selectClass, selectLabel, save })`), drawn with `applyTone(element, { tone, hex })` in `tasks/card-marks.js` (`--card-tone`, `--card-tone-ink`); never an inline style in a template |
| The format of a card's title and body by a rule (its settings: two `.fv-section` sections one under the other, the choice row `#choiceRow`, `ColourField`, `Checkbox` size `md`) | `data-fmt="bold italic strikethrough underline"` and the property `--fmt-colour` on the element, drawn by `[data-fmt~=…]` in `components.css` (`applyFormat` in `tasks/card-marks.js`); a custom colour of the *Colour* rule is the property `--card-tone` (`applyColour`); no inline style attribute |
| The sorting of the lanes: the settings area, the mark in the lane header ([ADR-107](../architecture/adr/107-sort-rules-of-the-lanes.md)) | `sort-pane.js` (the fourth area of the board's settings: the board default and the lanes on the left, the mode and the criteria on the right, built from `Sortable`, `ActionMenu` and the shared icons), the pure `sort-model.js`; a sorted lane shows the `sort` icon (`.lane__sort`) with the rule in words as its tooltip and takes no reordering by drag inside it. The editor itself is the shared `sort-editor.js` (`SortEditor`: the mode, the criteria, the saving), drawn by `sort-pane.js` and by `lane-sort.js`, the *Sorting* area of a lane's own settings; criteria *Waiting for you*, *Running now* and *Last activity* (ADR-107 addendum 1) |
| Pinned cards: the rail entry, the pin on the card and the drag rules ([ADR-108](../architecture/adr/108-pinned-cards.md)) | the `[data-card-action="pin"]` of the artifact window's rail (`web/navigation.py` `NavActionEntry("pin")`, before Archive; `artifact-dialog.js` `showPin` turns the words into *Unpin card*, disabled for an archived card); the quiet `[data-pin-task]` pin (`icon-button--quiet icon-button--xs`, the mock pin's icon) in the corner of a pinned card, a click unpins; the pure `pin-model.js` (`dropPlan`, `landingPosition`, `positionBetween`) is the one place of the drag rules, used by `dnd.js` and the keyboard reorder in `main.js`; `sort-model.js` puts pinned cards first |
| A progress bar, and the progress of a parent card ([ADR-109](../architecture/adr/109-lane-meaning-and-progress-of-a-parent.md)) | the native `<progress class="progress">` of `components/progress.js` (`progressBar`, `setProgress`: a quiet track, the accent fill, a read-only picture; the numbers are text beside it and the accessible name), styled once in `components.css`; the row `.task-card__progress` of the board card has the bar, "3 of 5" and the check mark `[data-done-task]` (the shared `icon-button--quiet icon-button--xs`, shown only by `closeCheck` in `tasks/progress-model.js`: every child done, the parent not done itself, a done lane exists; one done lane: a click moves the parent, several: the shared `ActionMenu`) |
| A page of settings in tabs | `tabs.js` with one `FormView` per tab (a section of a form manifest names its `tab`), the tab kept in the address (`#storage`): Settings → Personal. A tab whose values need one request and an explicit Save is a hand-written panel instead of a form view: `settings/run-limits-panel.js` (*Execution*, `#execution`: the two run limits saved together; the old `/settings/run-limits` redirects with 303) |
| The handle of a manifest window and its menu | `window-layout.js`: a round `layout-handle` with a 3x3 grid of dots on the top edge of the panel, in the middle (the colour family `--layout-accent`, teal, used by nothing else); its menu is the menu component as `menu--layout` (a coloured top edge and a title). Only windows that are YAML manifests have it (ADR-063) |
| Arranging a window | `layout-arrange.js` draws the structure (areas as dashed outlines, fields as bars, a `lw-grip` each), `layout-model.js` holds the moves (pointer drop and arrow keys, a field into any area, areas of one's own with `addArea`, `renameArea`, `deleteArea`; unit-tested); the banner is `lw-banner`; the tile that adds an area is a `button button--ghost button--sm lw-add`, the title of an own area is an `inline-name`, its bin an `icon-button is-danger`; an empty list shows `lw-hint` ("Drop settings here") |
| A text edited in place | `inline-name.js` (also the name in the title of a window that saves: rule 6) |
| A person or system as a round shaded circle | `avatar.js` (the kind is the icon and the accessible name; `initials` for a person later) |
| The marker of a timeline entry | `tasks/history-marker.js` |
| The change log of a pipeline, action, guard or agent: the **Changes** tab next to Versions in the detail panel of the four management pages (who, what, when; the assistant has its own icon and name; "Load older" pages by the cursor of the route; a new entry appears after `definition.changed`) | `changes/changes-view.js` (`renderChanges`, `changeRow`: the `history-list` rows of `history.css`, no card parts), `changes/changes-model.js` (pure: `sentenceOf`, `actorName`, `markerOf`, `withFresh`), `tests/js/definition-changes-model.test.mjs`; ADR-126 |
| A chip with a status | `.history-chip` in `history.css` |
| A quiet label that is not a control ("Soon") | `.tag` in `components.css` (`--accent-soft` fill, primary text); in a menu: the `tag` option of `action-menu.js` |
| A bar for selected rows | `selection.js` and `bulk-bar.js`; a page that offers a rerun puts a `[data-bulk-rerun]` button left of *Clear selection* and passes `onRerun` and the `rerun` state of `render()` ([ADR-099](../architecture/adr/099-origin-names-and-rerun.md)) |
| A question to the user ([ADR-103](../architecture/adr/103-questions-to-the-user.md)): the chip, the reply button and the answer window | the chip *waiting for you* of a card with `open_questions` (`board.js` `#waitingChip`, `question-model.js` `waitingCount`; its own tone, before the state and label collection); in the Comments tab a question has the tag `[data-comment-tag]` and, while it is open, `[data-comment-reply]`, an `icon-button` with the `rerun` glyph (`comments-tab.js`, `question-model.js` `canReply`); the window is the form manifest `ui/forms/answer.yaml` in the manifest dialog (`answer-window.js`) with the shared widgets `markdown-view` and `markdown-editor` (`form-widgets.js`) and, on the right, the card navigation with the shared start target (next row), all three entries empty and required |
| A window that decides between two things ([ADR-105](../architecture/adr/105-yes-no-question-resumes-the-pipeline.md)): the yes/no question | `ui/forms/approval.yaml` in the shared manifest window (`static/js/tasks/approval-window.js`): the question (`markdown-view`), an optional note (`markdown-editor`), and in the footer a **second submit button** next to the primary one (`manifest-dialog.js` option `secondaryLabel`, `[data-submit-secondary]` of `manifest_modal.html`; `onSubmit(values, which)` says which was pressed): *Reject* and *Approve*; no rail, no confirmation; the tag *Approved* / *Rejected* on the answer (`question-model.js` `tagOf`, `approvalRequest`) |
| The start target: Pipeline, Stage and Action as three rail entries ([ADR-103](../architecture/adr/103-questions-to-the-user.md) add.) | `components/start-target-rail.js` (`new StartTargetRail({ rail, picker, loadPipelines, loadChain, autofill, empty, onChange, isLocked })`, then `load()` and `setTarget()`; it reports, the caller decides what a choice means) with the pure model `components/start-target-model.js` (cascade, `settle`, `names`); used by the artifact dialog (`tasks/processing.js`, `autofill`) and the answer window; a manifest window gets a rail with `manifest_modal(id, title, rail=[...entries])` (size `rail`) |
| The card fields the selected pipeline needs, in the rail ([ADR-116](../architecture/adr/116-external-coding-agents-through-the-runner.md) add. 3) | the entry **Needed fields** between *Pipeline* and *Stage* (`web/navigation.py` `NavGroupEntry("needed")`, `only="edit"`): `tasks/field-rail.js` with `group: "needed"` is the same component and the same save path as *Fields* and draws only the fields the pipeline names (`tasks/needs-model.js` `shown`), each marked *(required)* or *(optional)*, a field the artifact lacks as `.card-field__error`; hidden while the pipeline needs none; the data comes from `GET /api/tasks/{id}/needed-fields` (`tasks/processing.js` `refreshNeeds`) |
| A button that is greyed for a reason and stays focusable | **Start processing** while a required card field is empty: `aria-disabled="true"` (not `disabled`), the shared tooltip `attachTip(button, () => reason)` (a function is asked each time, an empty answer shows nothing; `components/info-tip.js`), the shared disabled look; a click does nothing; the other reasons of that button (no pipeline, the stop switch) still use `disabled` and `title` |
| A text that may point at a card field: none / a fixed value / from a card field | `components/card-field-choice.js` (`new CardFieldChoice(input, {label})`, `attach()`, `sync()`) with the pure `components/card-field-choice-model.js` (`readSource`, `writeSource`, `fieldChoices`): two selects (`.card-field-choice`, `forms.css`) in front of the text input, which stays the one stored value (`${card.NAME}`, the text, or empty) so its saving, suggestions and hand-typed references are unchanged; in the node's settings window through the manifest `names: card_field` (`setting-controls.js` `CardFieldControl`; `override-row.js` takes the lists along), in the agent editor through `agents/runtime-card.js` `sourceSetting` |
| A panel under a trigger button that fades in and out (the filters of a list) | `components/popover-panel.js` (`PopoverPanel`), `.popover-anchor` and `.popover-panel` in `components.css`: the panel stays where it is written (inside a form its inputs stay in the form), a click elsewhere and Escape close it and the focus returns to the button; used by the filters of the Executions page ([ADR-091](../architecture/adr/091-board-search.md) addendum 5) |
| The overlay for executions the system ended ([ADR-106](../architecture/adr/106-uncontrolled-endings.md)) | `components/uncontrolled-overlay.js` (`UncontrolledOverlay`, started from `main.js` on every page; the markup is `uncontrolled_modal.html` in `base.html`) with the pure `uncontrolled-model.js`: long rows (`long-row.js`, bordered) with a kind chip, a row menu (*Open*, *Rerun* through the shared `tasks/rerun.js`, *Acknowledge*), the footer *Acknowledge all* and *Show in the overview*; one at a time; Escape closes it without acknowledging |
| The name of an origin (User, API, MCP, System, Run) and the line *Published by …* of a version | `components/origin.js` (`originLabel`, `publishedBy`, `channelName`): the one table, used by the executions, the history rows, the versions lists and a card's history; the person's label (*You*) stays in `comment-format.js` |
| Rerun a finished execution: the bulk button, the icon of a History row and the button of an opened execution | `tasks/rerun.js` (asks first only when the published version is another one than an execution ran with, the same on both pages; one request per execution; hands back what started and what was refused), `tasks/rerun-model.js` (the plan, the version change and the question, the state of the button, the result line); the icon `rerun` (a U-turn with tight corners) in `templates/components/icons.html` |
| A guard against leaving unsaved changes | `leave-guard.js` |
| A collapsible rail or a navigation group | `collapsible-nav.js`, `nav-group.js`; the entries of the artifact dialog rail are registered once in `web/navigation.py` and say where they exist (`only="edit"` for what needs a saved artifact, drawn `data-nav-only`, hidden by `.card-nav[data-context]` in `task-dialog.css`): the create dialog and the detail view share them ([ADR-114](../architecture/adr/114-nested-references-suggestions-and-artifact-navigation.md) section 5) |
| A list that is reordered by hand | `sortable.js` (a handle per entry; used by the field editor, the inputs of an agent and the sources of a Build Context node) |
| The changes of the Artifact node's Update and Create ([ADR-111](../architecture/adr/111-artifact-node-changes-cards.md)) | the `changes` setting type: `ChangesControl` in `editor/setting-controls.js`, the rows and the add select of the sources (`ge-sources`, `ge-source`) with a value field (names of the board as a datalist, `${...}` suggestions) and a field name for *Set field*; rules as pure functions in `editor/changes-model.js` |
| The sources of a Build Context node ([ADR-078](../architecture/adr/078-build-context-node.md)) | the `sources` setting type: `SourcesControl` in `editor/setting-controls.js` (rows with a handle, the name, the options of the source and a bin, a select that adds a source not used yet) with its rules as pure functions in `editor/sources-model.js` |
| Settings that override a default | `settings-group.js`, `override-row.js`, `options-panel.js`; the runtime card of the agent editor (`agents/runtime-card.js`) uses the same group for the external settings, with the shared `Combobox` (free text, suggestions) for the model |
| One row per runtime with its state and install buttons | `settings/runtimes-panel.js`, the *Runtimes* tab of Settings > Personal, shown only to the operator (the tab is hidden on a 403): a `st-rows` list, a row is `st-row` with `st-row__name` and the pinned version as `field__hint`, the state as the shared `card-label` badge (`data-tone`: neutral not installed, yellow update, green up to date), the primary and the ghost `button--sm`, the reason as `field__help st-row__note` under the row and as the `attachTip` tooltip of the `aria-disabled` button, the outcome in the page's alert bar (the busy answer 409 too); the button logic is `agents/runtime-model.js`: on while the installed version differs from the pinned one, off with *Up to date*) |
| A form with its own Save over choices from the server (the Assistant tab of Settings > Personal) | `settings/assistant-panel.js`, the *Assistant* tab (`#assistant`): the manifest `ui/forms/assistant.yaml` drawn by `FormView` in two columns (Model and Limits left, Tools right), the choices of provider, model and tools given as `overrides` from `GET /api/settings/assistant/options` (`settings/assistant-model.js`, pure: the models follow the provider and are dropped when it changes, an inactive provider is marked *(inactive)* and cannot be picked, a saved model that is no longer enabled is marked *(not enabled)*, the bounds of the numbers come from `limits`); the tools are the `chips` widget with `group` headings *Read* and *Write (only with Allow writes)* and the tool's description as tooltip (an option of `chips` may carry `group` and `title`); *Allow writes* is the `switch` widget, the token budget the `optional-number` widget; one Save (PUT) enabled only while something differs, *Not saved* beside it, *Saved.* after, the reason the saved choice cannot be used (`current.problems`) as `st-warning` above the form, a refusal of the server at its field (`field__error`; a text that starts with the field's name is placed there), the rest in `form-error`. No field for the system prompt, the runtime or the parallel sessions (one at a time for now) |
| A section with a state, one action and a fixed read-only source (the Handbook section of Settings > Personal > Assistant) | `settings/handbook-panel.js` and `handbook-model.js` (pure), in the *Assistant* tab under the definition: `st-facts` rows (*State* *Not loaded*, or *Loaded* with *Version*, *Source*, *Fetched*, *Pages*), the button *Update handbook* (the only thing that fetches the handbook; disabled and *Updating…* while it runs), the last result as one line (*Updated*, *Already up to date*, or *Update failed* with the reason in `st-warning`), and the fixed source as plain text (*Source: MichaOro/openArtifact, main*; no field, nothing to save). `GET /api/settings/handbook` and `POST /api/settings/handbook/sync`, browser only (card #283) |
| An overlay panel next to the main navigation that stays open from page to page (the assistant, card #273) | `templates/components/assistant_panel.html` (included by `base.html`, so on every page with the navigation, not on sign-in or errors), `static/css/assistant.css` (width `--assistant-panel-width`, 28rem; left edge follows the navigation, collapsed or expanded; short slide, none with reduced motion), `assistant/panel.js` (open, close, focus into the panel and back to the entry, Escape, the notice), `assistant/panel-model.js` (pure: `readOpen`/`writeOpen` in `sessionStorage` key `oa.assistant.open`, `notConfigured`), `assistant/early.js` (sets `data-assistant="open"` before first paint). The one entry is a `NavPanelEntry` of `web/navigation.py` (a button with `aria-expanded` and `aria-controls`, after a divider; no page). Slots for later cards: `[data-assistant-body]` (conversation) and `[data-assistant-footer]` (input); the event `assistantpanelchange` on `document`. `tests/js/assistant-panel-model.test.mjs`, `tests/e2e/test_assistant_panel.py` |
| The conversation in the assistant panel: a list of messages, one quiet line per tool call, an inline confirmation of a start, an input with Send and Stop (card #275) | `assistant/chat.js` (draws into the slots of the panel, sends and polls: `POST /api/assistant/sessions`, `.../{id}/messages`, `.../stop`, `GET .../{id}` every second at first, slower later, only while the panel is open; no stream) and `assistant/chat-model.js` (pure: `buildItems` turns a transcript into items, `pollDelay`, `canSend`, `statusNote`, `describeFailure`, `readSession`/`writeSession` with the `sessionStorage` key `oa.assistant.session`). The answer is drawn with the shared `components/markdown.js` (elements and text nodes only; links http(s) with `rel="noopener noreferrer nofollow"`), the copy button is the shared `CopyButton`, the buttons are `button--primary`/`button--ghost` `button--sm`, the input a `field__control`; everything else (user text, tool lines, results) is plain text. A tool call is a `<details>` line (name, short summary of the cut arguments, a check or a cross) that opens to the arguments and the result. The start question is the block `.assistant-ask` ("The assistant wants to start a pipeline.", card and pipeline, *Confirm* and *Decline*): *Confirm* sends the fixed message "Yes, start it." with `confirm_start: true`, *Decline* "No, do not start it." without it; the block then shows the result or "You declined the start." Enter sends, Shift+Enter is a new line; the log is `role="log"` `aria-live="polite"`; the working indicator is calm and static with reduced motion. States: not set up (the shell's notice, the input is hidden), busy, emergency stop, limit, stopped, failed, a deleted id in the tab (silently a new conversation). Extension points: `chat.open(id)` (the history of card #274), `chat.reset()`, `chat.sessionId()`; the phone layout (#276) changes only `.assistant-chat` CSS. `tests/js/assistant-chat-model.test.mjs`, `tests/js/assistant-chat-markdown.test.mjs`, `tests/e2e/test_assistant_chat.py` |
| The assistant panel on a smartphone: the whole screen below 640 px (card #276) | `static/css/assistant.css` (the `max-width: 639.98px` block: `fixed`, `100dvh`, `z-index: 35`, safe-area insets, 44 px header controls and start buttons, 16 px input, scroll lock on `<html>`/`<body>` through `:root[data-assistant="open"]`), `assistant/panel.js` (`followKeyboard`: `--assistant-vv-height`/`--assistant-vv-top` from `visualViewport`), `assistant/panel-model.js` (`visibleBox`, pure). 640 px and above is unchanged; the code block scrolls inside itself, long words wrap. `tests/js/assistant-panel-model.test.mjs`, `tests/e2e/test_assistant_mobile.py` (390 x 844, touch, simulated keyboard, resize across the line, German) |
| Rules with all/any conditions | `rule-builder.js` (the conditions), `rule-editor.js` (one rule: conditions and what to do; with the option `multipleActions`, which the card rules turn on and retention and guards leave off, the *Then* is a list of rows, each with its own choice and settings, the shared `move-buttons.js` arrows and a bin, and a *+ Then* button up to six; the settings kinds include `radio` (the shared `RadioGroup`), `label-effects` (a `RadioGroup` per label) and `suggest` (the shared `Combobox` with free text, the pick list of *Remove a mark*)), `rule-list.js` (the front door: a row per rule with its switch, name and a line about it, opening, taking out with Undo; data in `rule-list-model.js`) |
| A reference to a node in a short text (the line under a card's name, the inspector's subtitle, a check message): its name, never its id | `editor/reference-names.js` (`displayText(text, nodes)`, `displayConfig(config, nodes)`), used by `NodeView.caption(node, nodes)` / `subtitle(node, nodes)`; the check's messages by `_Checker.readable` ([ADR-082](../architecture/adr/082-references-by-id-and-the-publish-check.md) addendum 3) |
| A `#` reference in a text | `reference-picker.js` |
| A `${...}` reference in a text or lines field (the list of the card, the inputs, node results, variables, secret names; typing `${` or Ctrl+Space opens it) | `editor/reference-suggest.js` (`suggestReferences(input, source, { allowSecrets, scope })`) with the pure part `editor/reference-completion.js`; a setting asks for it with `references:` in its manifest (`context`, `all`, or `prompt` for an agent's prompt: the artifact and the inputs only, the agent's own inputs first, and a closing hint line that results of other nodes go through the input mapping); the agent page uses it for its two prompts ([ADR-114](../architecture/adr/114-nested-references-suggestions-and-artifact-navigation.md) section 2). **One look for every group (card #224):** a group is one row with its own icon from the shared set, drawn by the list (`.popover__icon`, size and colour owned by `components.css`, no icon CSS in an editor): `card.` the `card` icon, `input.` `plug`, `var.` `tag`, `secret:` `key`, a node group the icon of its kind (`menu_icon` of the manifest, the one of its card); a row's text is what will be written, so the node form keeps its parentheses `(Name).` (they are the syntax of `${(Name).field}`) and the fixed heads have none; the detail words are always `t()` keys (`editor.reference.*`), a node group says `{kind label} node`; an input the agent takes from the artifact is told apart (`an_agent_input_artifact`). A group is drawn only when it has a candidate (no earlier node, input or variable: `card.` alone); `secret:` only with `references: all` and a stored secret; `tests/e2e/test_reference_lists.py` lists the fields. Never build a second list |
| The guards of a scope: one shield and its popup (names, switch, Detach; "Add a guard"; a group *In the action* on an action card); the popup has two layouts: its two buttons sit side by side, and **stacked** when it opens from a stage header or a card (`what.stack`, class `gd-popover--stack`) | `editor/guards.js` (`shieldButton`), `guards/guard-popover.js` (a `popover` with `popover__option`, `ge-switch` and catalog buttons) |
| An icon | `icons.js` (`icon("name")`), the paths in `templates/components/icons.html`; a node kind's glyph in the menus is its manifest's `menu_icon` (else `ui.icon`) |

## The setting row

One row for every removable setting of a node window ([ADR-074](../architecture/adr/074-setting-row-and-durations.md)); a control does not
position its own bin, the row does. For people and for later agents:

1. **Anatomy:** label (with its (i)) above the control, or on the line of the control for a switch; the control in a column that gives way
   (`min-width: 0`); the **end action** (the bin) in a column of its own, fixed width, on the line of the control; messages under the row.
2. **No overlap, by construction:** nothing in a row is positioned absolutely over another thing. Pass the bin as `end` to `field()` /
   `createControl(..., { end })`; a test measures that it starts after the control ends and lies on its line.
3. **A switch** sits on the line of its label; what depends on it shows below only while it is on, and Off keeps the values.
4. **A time is a number and a unit** (`DurationInput`): ms, sec, min, stored as milliseconds, shown in the largest unit that divides the
   value evenly. Nobody converts 3467 ms into seconds.
5. **Defaults** are shown (the added row starts with them and the menu says what applies meanwhile); a setting whose row would otherwise
   show what is not kept is stored when it is added.
6. **Bounds** are the server's and both sides say them in plain words with the reason ("a whole number from 2 to 10"), under the field;
   nothing is sent while a value is wrong.
7. **Taking it away** is one click on the bin, and it also takes away a value saved while the row was still "just added".

## Management pages

The pages of pipelines, actions, agents and guards use ONE frame (ADR-069), so they behave alike: a click selects and shows the panel, a
double click and the pencil open the editor, the bin asks first, the arrows, Home, End, Enter and Delete work on the list.

```js
const page = new ManagementPage(document.querySelector("[data-management]"), {
  name: "actions", label: "Actions", itemKey: (item) => item.id,
  tabs: [{ key: "pipeline", label, icon: "action", match: (item) => item.purpose === "pipeline" }],   // optional
  search: (item) => `${item.name} ${item.description}`, tagsOf: (item) => item.tags,                // both optional
  sorts: [{ key: "name", label: "Name (A-Z)", compare: (a, b) => a.name.localeCompare(b.name) }],
  card: (item, view) => element,           // the content of a card (view "cards") or of a row ("list")
  deleteBlocked: (item) => "why it cannot be deleted" || null,   // optional: the bin is disabled and says why
  panel: { icon: (item) => "action", title: (item) => item.name, chips: (item) => [chip("Draft")],
           tabs: (item) => [{ key: "overview", label, render: (body, item) => {} }, { key: "versions", label, disabled: true, render() {} }] },
  onOpen, onEdit, onDelete,                // each gets the item; the page asks before it deletes
});
page.setItems(items);  page.refreshPanel();
```

The page markup is one `<div data-management>`; the stylesheet is `management.css`. A card shows no picture of its graph (too much unrest, ADR-069 §7): the Graph tab of the panel draws it with
`new GraphPreview(host, {scene: sceneOfGraph(detail, isTool), typeOf, node: 44})` (the graph as `GET /api/pipelines|actions/{id}` or one version gives it: nodes with `stage_id`, edges with ports). `lazyPreview(host, () => loadScene(item))` (drawn when it comes into view) is not used any more and is in quarantine.
The toolbar has two rows when the page has tabs: search, order, "Per page" and cards or list on row one, the tabs and the filter on row two; without tabs the filter follows the order on row one.
Put the page's own facts in `mg-facts` (a `<dl>`), sections in `mg-section`, chips with `chip(text, {glyph, tone})`. The window that makes or changes an
entry is a form manifest drawn by `ManifestDialog` (ADR-065), opened from the *Properties* button of the panel and from the page's *New* button.

The room of the detail panel is reserved (two thirds entries, one third panel, a quiet `panel.placeholder` line without a selection) so that
the entries do not move when one is selected; the page size ("Per page") is part of the toolbar next to the switch between cards and rows (ADR-069 §6) and follows the room: the base is the number of whole columns times whole rows that fit the area (at least 12), the choices are the base and twice and four times the base (never over 500), and the browser remembers the step, not the number (ADR-069 §12, `page-size.js`). A page passes no page size. The rows of the archive are two lines (title and number, then the lane the card came from and the day of archiving), set by `data-page="archive"` on the root (ADR-069 §13); the other pages keep their rows. The same two-line row is the **long row** (`components/long-row.js`, `.long-row`) for lists outside the management pages: the accordion of the Grouped board view and the list of the archived children of a card (ADR-095 add.2); one control with an optional menu button.

**Cards** (ADR-069 §9): every card of every management page has one size (19 rem by 11 rem, `--mg-card-w` / `--mg-card-h`; ADR-069 §10) and one arrangement, built by
`cardBody({title, text, chips, facts, date})` of `management-page.js`: the title on top (two lines, then "…", clear of the pencil and the bin), the text in the
middle (two lines, only when there is one), at the bottom one row of chips (never wrapped), one line of facts and the date on the last line. A page never builds its own card markup. The grid is
`repeat(auto-fill, 19rem)` and does not stretch.

**Draft / published mark of an editor** (ADR-069 §9, ADR-070): `editorChip(graph)` of `editor/versions-tab.js`, in the toolbar beside "All pipelines" /
"All actions": "Draft" or "v3 published", following the changes of the editor.

A list that only reads (the archive of the board, ADR-071) passes `readOnly: true`: its entries have no pencil and no bin and a double click opens
nothing. It is `tasks/archive-view.js`, shown by the board's menu entry *Show archive* / *Hide archive*.

## Dialogs are sized by their content

A dialog is **as large as necessary and as small as possible, but cleanly readable**. This holds for every overlay; the
exceptions are named, not implied.

- A dialog shrinks to what it holds, never below `--dialog-min-w` (20 rem), and grows to `--dialog-cap-w` (40 rem);
  beyond that its text wraps and its body scrolls. On a narrow screen it is never wider than the window minus the gutters.
- A form control inside a dialog keeps a usable width (16 rem) so that a dialog with one select is compact, not a sliver.
- A dialog that needs more declares it on its `<dialog>` with `data-dialog-size` and says why in `data-dialog-reason`
  (the `modal()` macro takes `size=` and `reason=`): `wide` (still sized by its content but may grow to 64 rem: columns,
  rule builders, tables), `full` (up to the whole window), `artifact` (the artifact dialog: a form column and a rail,
  sized once from its content height) or `rail` (a manifest window with the card navigation on the right, 46 rem at the most:
  the window that answers a question).
- `tests/e2e/test_dialog_sizes.py` holds the list of declared exceptions. Adding one is a decision that shows up in a diff:
  the test names the dialog and the owner confirms it. Today: the artifact dialog (`artifact`), the dialog of a node's
  settings, the guard window, the retention rules, the artifact fields, an agent version and the Workbench of a card (`wide`).
- Never set a fixed width on a dialog or on a single dialog's CSS: use the two tokens or declare the exception.
- A dialog does not become a long column: its sections are components that sit in a two-column grid where the width allows it
  and stack below that (binding rule 2 above).

## Texts of a node

The settings of a node, its card and its ports are read in a narrow dialog, so their texts are short. One rule for the English
source (`graph/nodes/*.yaml`) and, a quarter longer, for every language (`tests/test_node_texts.py` keeps it; an exception is named there
with its reason, and an exception that is not needed any more is removed):

| Text | Rule |
|------|------|
| Label of a kind or a setting | At most 3 words, no full stop |
| Title of a group of settings | At most 4 words |
| Help (the tooltip of the (i)) | At most 2 sentences and about 220 characters. All of the explanation is here, warnings included: a field shows no explanatory line |
| Placeholder | At most 60 characters; an example, not an instruction |
| Option of a select | At most 3 words (`option_labels` gives a stored value another shown text) |
| Port | At most 2 words |
| Card caption | One line, no sentence; the parts filled in are `{...}` |
| A note under a field (the server's answers excepted) | One sentence |

A value that is long in itself is never shown whole: a row that names what a setting inherits (a prompt of thousands of
characters) shows a one-line preview and the whole text in its tooltip (`preview` in `agents/model.js`).

## Cards of the pipeline view

The cards on the canvas have a size and a title rule, so a column of them looks calm (the owner's decision after a comparison of widths):

- **Sizes:** an **action** card is 228 x 76 px (`ui.size` in `graph/nodes/action.yaml`). The flow cards (agent, code, http, set, github, postgres, sqlite, artifact, context, switch)
  keep the size of their behaviour (250 x 84, an `if` 250 x 104); the plain ones (Trigger, Timer, Complete), the tools and the pipeline card keep theirs too. The ports are placed from the size, so a change of
  a size moves the ports and the edges with it, and the stage's slot heights follow (`slotHeights`).
- **The title reserves two lines, always:** on an action card and on the flow and switch cards the name has a fixed height of two lines (`min-height: 2.3em`, `line-clamp: 2`), so a card does not change its
  height whether the name needs one line or two; a one-line name leaves the second line empty and a longer one is cut with an ellipsis at its end. The kind label (`Action`, the caption of a flow card)
  stands under the title block with a gap of 0.3 rem, so it never touches the second line, used or not. The whole name stays the tooltip (ADR-082).
- **The icon list** (mock pin, shield) lies in the top right corner, beside the title text and not over it: the card keeps its right padding for it and for the port labels.
- Stage cards (their header), tools and the Output card are not part of this rule: their names stay on one line.

## Flexible icon lists

A row of small icons whose members come and go (the corner of the canvas, the corner of a node card) follows **one rule**, so that nobody invents another:

- **Fixed order:** every entry has its own place in the order (`order`), not a slot. A new entry takes its place between the others, never at the end by accident.
- **Only what is active is shown:** an entry that is not active is not in the list at all. With four possible entries of which only the second and the fourth are active, those two sit next to each other: **no gap, no placeholder** for the first and the third.
- **Anchored at the right edge, growing to the left:** the right-most entry (the shield on a card, the "+" in the canvas corner) keeps its place; the others are added on its left.
- **Declarative entries:** an entry is a line (key, order, visibility, icon, label, what a click does); another icon costs one line. One base, `components/icon-list.js` (the pure logic is `icon-list-model.js`), serves every such list; a list is a **variant** of it.
- **One hover:** the icons are quiet icon buttons (`icon-button--quiet`), whose hover tint shows that they can be clicked; no list has its own hover. The glyph sits in the **centre** of a square hit area (24 px on a card, 40 px in the canvas corner): `.icon-button` has no padding of its own (the browser's 1px 6px is wider than the content of a 24 px button and pushed the glyph 3 px to the right); `tests/e2e/test_icon_list_glyphs.py` measures it for every variant, normal and hover.

**One base, thin variants.** `IconList` (`icon-list.js`) holds the entries, the order and the no-gap rule; a variant (`defineVariant` in `icon-list-model.js`) says only what differs: a `name`, the **whitelist** `allow` of the keys the list may show (any other key is refused with an error that names the allowed ones, so a misspelled or foreign key cannot slip in), the **order table** `order` (key to place), what an inactive entry is (`inactive: "hide"` keeps it in the page with `hidden`, `"detach"` takes it out), the data attributes of an entry's element, the CSS class of a button the list makes (the size) and, outside the variant, the **host** (the element the CSS anchors at the right edge: the canvas corner's row, the card's `.ge-node__icons`).

Used now: the status bar of the canvas (eye of the observe mode, stop sign, shield, "+": the variant `STATUS_BAR` in `status-bar.js`) and the node card (skip marker of a dry run, mock pin, shield: the variant `CARD_ICONS` in `card-icons.js`) and the header of the card dialog (the artifact number, *Back to board*, the close button: the variant `HEADER_TOOLS` in `header-tools.js`, ADR-095 add.2).

**The skip marker** (`components/skip-marker.js`, pure part `skip-marker-model.js`): a node card on the flow page whose step a dry run (or an observed run) skipped shows the *fast forward (two arrows)* icon, the "wind forward" of old recorders, as the first entry of the card's list, left of the mock pin and the shield. Its tooltip says what the node would have done (*Skipped in a dry run: would have waited 3 s*; German *Im Dry run übersprungen: hätte …*). The same icon (small, with that text as its title) stands beside the state of the step in the path list, and a button with the shared tooltip beside the outcome in the step detail of the history. **Dimmed means "not reached":** a skipped node was passed in the flow, so it keeps the look of a node that ran; only a node the run never came to is dimmed and dashed. **The skip marker and the mock pin never meet on a node:** a node that handed over a mock was processed, not skipped, and a step an observed run could not see (`data.not_observable`) has neither.

**The Execution Trace** (the right area of the execution page, `execution/flow-panel.js`; the rounds are `execution/trace-view.js` over the pure `trace-model.js`): three registers with the shared `Tabs`
(*Overview*: path, details, the output of the step; *Trace*: only for an agent step; *Context*: the run context), the chosen one in the address (`#overview`, `#trace`, `#context`) and kept while other
nodes are selected (a node without rounds shows Overview). Trace: the **newest round first**, three shown, *Show more rounds* (a chunk of twenty, no counts), **the first round last** as an anchor; a round is an
accordion row (`details`) that is open while it works or has a failure; a **Live** pill (paused when scrolled away), a search and a filter (all, errors, tool calls). Events are names, states and times, no message texts.

**A third variant** costs: a whitelist and an order table in a `defineVariant` call, a size (the button class), a host element with its anchoring CSS, and one `add` per entry. No new arrangement code.

## Exceptions that exist today

| Where | Why it is not a catalog component |
|---|---|
| `inline-name.js` (lane names, the name of a pipeline, an agent's identity) | It reads as the heading until it is hovered or focused |
| The lane chip in a dialog header (`modal__subtitle`) | It is tinted with the lane's hue |
| The statistic tiles of the Executions page (`ex-count`) | A tile that filters the list |

## For a third party

Load the application's stylesheets (they are in the page already for anything rendered by the application) and write plain
HTML with the classes above. Do not copy the CSS and do not define colours: a copy would not follow a theme change or a
fix to the catalog. If you need something the catalog does not have, ask for a variant (see the checklist) instead of
styling it yourself.

## Checklist for a change that adds or changes a control

- [ ] The control is a catalog component; if not, a variant is added to `forms.css` (or `components.css`) with tokens for
      both themes.
- [ ] No colour literal and no `opacity` for a state in the change.
- [ ] Icon-only controls have an accessible name.
- [ ] `tests/e2e/test_ui_catalog.py` passes; a new page or dialog is added to its list; a new variant is added to its matrix.
- [ ] You looked at it in the light and in the dark theme.

## The copy button

One component copies a long text whole (`components/copy-button.js`); a block that has long text gets it with one line, `attachCopy(block)`.

- **Where it sits:** inside the block, at its top right, 24 x 24 px with the glyph centred (the rule of the icon buttons). The block is wrapped in a `.copy-host`; the host does not scroll, the block
  inside may, so the button **stays in view while a long block scrolls**. A copy button never covers text: the block gets right padding (`.has-copy`) while the button is shown.
- **What it copies:** the full text, not what is visible: the whole output of a step however far it has scrolled, the Markdown of a body as written (not the drawn headings), the pretty-printed JSON of the
  Data block, the current value of a field (also one that is being edited). It copies what the page shows; a masked value is never read.
- **When it is there (the visibility rule, `shouldOffer`):** the text is not empty and has more than one line or at least 80 characters. A short single line (a name, a number, a one-line title) has no
  button: selecting it is quicker. A field the user fills with prose (a prompt, a body, code, the output of a mock) passes `always`: it has the button as soon as it holds something. The button follows the
  text: it appears and disappears as a field is typed in or a block is filled.
- **What it says:** after a click the icon is a tick for 1.5 seconds and its name is "Copied" (announced politely for a screen reader); where the clipboard is not allowed (an insecure page, a denied
  permission) it shows "Copying is not possible here" for a moment instead of failing silently.
- **One writer:** `copyText` is the only code that writes to the clipboard: the text "Copy" buttons of a long text (`clamped-text.js`), of the run context and of the token window use it too.
- **Not in a header:** step headers and status rows have none; the button belongs to a text block.
- **The expand control (ADR-096):** next to the copy button (copy first, then expand), only while the text has a scrollbar in its room, and it comes and goes with the content and the size. It opens
  the whole text in the **reader** (`components/reader.js`, one `#reader-modal` per page): a window in the shape of the artifact dialog up to the screen edge (the dialog size `reader`, whose
  proportions are the ones of the artifact dialog, held once in `modal.css`), scrolling inside. The reader has the copy button and **no** expand control. A field is shown as its value, any other
  block as a copy of itself (a rendered body stays rendered). `attachCopy` offers it by default; `attachCopy(block, getText, { expand: false })` does not.

**The line from a tool to its agent** (`attachmentPath` in `editor/geometry.js`, the same for every tool kind, in the editor and on the flow page): a tool below its agent keeps the short curve from the top of the tool up to the agent's *Tools* port; a tool above or beside it goes round, above both cards, past both on the nearer side and up to the port from underneath. A line never runs through a card (ADR-079, addendum 1). Its line style is the one of the connection: the bar that shows when a connection is hovered or selected has the same buttons on every connection, a flow edge or a tool's attachment: the pencil with *Curved*, *Straight* and *Elbow*, and the bin (ADR-093).

**The kinds of connection are data** (`static/js/editor/edge-kinds.js`): one row per kind says how its line is routed, whether it ends in an arrow, which styles its bar offers, whether its source hangs on its target (copied with it, not levelled with stage ports) and how the flow page decorates it. A function that must treat a kind differently reads a property of the row (`kindOfEdge(edge)`), never the name of a kind or a port; `tests/test_edge_kinds.py` fails when it does. A new function for connections (a style, a label, a colour) is written once and applies to every kind. A new kind of connection is one row and, if its line needs a new route, one builder in `geometry.js`.

**The way back of a loop** (kind `loop`, card #238, ADR-121): the connection that arrives at the input *Next item* (`next`, the bottom of a loop node) is one kind of connection for every loop node (For Each and Repeat; for Repeat the input is *Next round*). It has the line, the arrow, the width and the three line styles of a flow edge; it is told apart by its **route** (`backPath` in `editor/geometry.js`: out to the right of the last node of the branch, down below both nodes by the same distance as every other routed line, left under the loop node and up into its bottom port, so it runs below the nodes whatever their places are), by a **dashed** line and by a **word on the line**: the pill *repeats* (`edge-pill.js`, tokens only: `.ge-edge__pill`). The input *Next item* has a dashed ring like the line that arrives there and its name stands beside the line, not under it. It is not levelled with the ports of the other nodes (`levelsPorts: false`). On the flow page the pill is replaced by the **count**, `×8` (`flowDecoration: "count"`, the title says "gone along 8 times"); any other edge that was gone along more than once shows its place and its count (`2 ×3`). Text carries the meaning, the dash and the position only support it. The *For Each* card shows its progress in the badge of the flow page: *Item 4 of 8* while it runs, *8 of 8* when it is done. A loop node is drawn by the manifest (ports with `side: bottom`, labels, caption, colour `branch`; icon `refresh` for For Each and `repeat` for Repeat) and has no view class of its own. The *Repeat* card says *Round 3 of 5* while it runs and *3 of 5 rounds* when it left by *Limit reached* (`loopProgress` in `execution/visit-model.js` gives `{round, maxRounds, done}`, `loopText` in `flow-view.js` the words).

**Items in the history** (`tasks/item-groups.js`, `tasks/history-detail.js`): the steps that ran for one item of a For Each are one folded group, *Item 3 of 8: src/main.py* (the number, the count and the preview come from the step that starts the item), marked *failed* in words when a step of it failed. A failed group and the newest one are open, the others folded; what the user opens or folds stays when the steps are drawn again. Every step of such a group carries a flag *Item 3* (`data-step-item` in `history_step_template.html`, which the flow page shares with the history; the slot `data-step-lists` is unchanged). Steps outside a loop stand alone as before.

**Rounds in the history** (the same `tasks/item-groups.js` and `tasks/history-detail.js`, card #239): the steps of one round of a Repeat are one folded group, *Round 2 of 5* (`data-round` on the group), with the same rules for opening, the flag *Round 2* on every step (`data-step-round`) and *failed* in words. A step with an item and a round is in the group of its item (the groups are not nested). The step that leaves by *Limit reached* has no round; its facts line says the measures and why it stopped (`repeatFacts` in `tasks/history-step.js`: *Measures: 3, 1, 1*, *Stopped by: no progress*). The setting `loop_max_rounds` is the field *Rounds per Repeat* on *Settings > Personal > Execution*, an ordinary field of the run limits form (`settings/run-limits-panel.js`).
