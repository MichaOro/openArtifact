# ADR-096: A text that scrolls can be opened whole in the reader, next to the copy button

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (adds to the copy button of the UI catalog, which had no ADR; the dialog sizes of [ADR-059](059-one-catalog-of-ui-building-blocks.md) get one more declared exception)  
**Implemented in:** `static/js/components/copy-button.js` (the expand control beside the copy button), `copy-model.js` (the rules, pure: `isScrollable`, `runsPast`, `shouldExpand`), `reader.js` (the window), `templates/components/reader_modal.html` (the window, once in `base.html`), `static/css/modal.css` (`data-dialog-size="reader"`, the shared proportions) and `components.css` (`.copy-expand`)  
**Affected chapters:** guide [UI catalog](../../guides/ui-catalog.md) (the copy button)

## 1. Context

The copy button (`attachCopy`) sits in the corner of every long text: the output and data of a step, the prompts of an agent, the body of a card, the long settings of a node. Such a text
often sits in a small block that scrolls: reading a long output means scrolling a window of a few lines. The owner wanted to see such a text whole, in the way other tools offer an
*expand* control next to *copy*.

## 2. Decision

- **An expand control sits next to the copy button**, in the same `.copy-bar`, after it (copy first, then expand; a hidden one leaves no gap). It is there **only while the copy button is
  there and the text has a scrollbar in its room**, and it comes and goes as the content or the size changes (a ResizeObserver on the block and on the box that scrolls around it, and the
  block's own content observer: no polling).
- **"Has a scrollbar in its room"** (`textScrolls`): the block scrolls itself (`scrollHeight` above `clientHeight` by more than 2 px, the tolerance of a border or a rounded height), or the box
  around it scrolls (the nearest ancestor with `overflow-y` auto or scroll; the page and a window's own overlay do not count) **and cuts the block off**: the block starts within the box's room and
  ends beyond it (`runsPast`, computed from the block's place in the box's content, so it does not change as the box is scrolled). A short block above the fold of a box that scrolls for other
  reasons is whole and gets no control. A block that starts below the fold is not cut off by it either. This is the rule of the owner's words ("as soon as a scrollbar would appear"); a card body a
  little shorter than the window's room, in a window that scrolls only because of the title above it, gets no control: it is seen whole by scrolling once.
- **The reader** is one window per page (`#reader-modal`, `base.html`), a native `<dialog>` of the shared modal component (focus trap, Escape, overlay click, focus back to the opener). It is
  declared as the dialog size `reader` (with its reason, listed in `tests/e2e/test_dialog_sizes.py`): **the artifact dialog's shape up to the screen edge**, the height is the window's height
  less the dialog padding on both sides, the width follows from it, `clamp(base, ratio * height, max)`. These three proportions (`--dialog-base-w`, `--dialog-ratio`, `--dialog-max-w`) now live
  once on `.modal` in `modal.css`, for the artifact dialog and the reader alike; the feature holds no proportion of its own. The body scrolls inside, header and footer stay.
- **What the window shows is what the block shows.** A field is shown as its value in a `pre` (line breaks kept, wrapping). Any other block is shown as a **copy of itself** (a deep clone without ids
  and without the copy classes), so a rendered Markdown body stays rendered and an output block keeps its look; the limits of height of the original are lifted in the window.
- **Inside the reader there is the copy button and no expand control** (`attachCopy(…, { expand: false })`): the text is shown as large as the window allows, and it is not expanded again, also not
  when it scrolls there. The copy button keeps its behaviour and its look: it copies the full text.
- **Every place with a copy button has the control** (it is the default of `attachCopy`; `new CopyButton` alone does not offer it): a short text or a field that fits never shows it, because there
  is no scrollbar. The expand control has the class `copy-expand`, not `copy-button`, which names the copy button alone.
- **The reader's Escape handler is registered when the module loads**, before the pages' own: a page that leaves an Escape alone when `defaultPrevented` (the flow page deselects its step on Escape)
  must see the reader's Escape as handled.

## 3. Consequences

- A long output, prompt or body can be read whole without a new page; the window is the same everywhere.
- The block makes room for a second button while the control is shown (`.has-expand`, right padding); the control is decided from the text as it stands, so a field whose text just fits does
  not flicker.
- A block that is part of a page that rebuilds it (a re-render) gets a new control with it; nothing needs to be released.
- A text is shown as a clone: styles that depend on the block's place in the page (a rule on an ancestor) are not carried into the window. The blocks that use the copy button style themselves.
