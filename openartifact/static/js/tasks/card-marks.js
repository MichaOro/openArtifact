/* What a card looks like because of the rules (ADR-071): the server derives `marks` for every card
 * (`{done, labels: [{text, tone}], colour: {tone, mode, hex?} | null, format: {title, body} | null}`) and this draws them, on the board's card, in the card
 * dialog and in the previews of the rules editor. Nothing here is stored on the card: the marks follow the rules.
 *
 * A custom colour (`tone: "custom"`, `hex`) and the colour of a format are set as CSS custom properties (`style.setProperty`: the page has no inline style
 * attributes); the effects (bold, italic, strikethrough, underline) are the words of `data-fmt`, drawn by the stylesheet. */

import { chipInk, normaliseHex } from "../components/colour-model.js";
import { surfaceColour } from "../components/colour-field.js";
import { actionsOf } from "../components/rule-model.js";

export const TONES = ["green", "red", "yellow", "blue", "neutral"];
/** The tone of a colour of the owner's own: it comes with its hex. */
export const CUSTOM = "custom";
export const EFFECTS = ["bold", "italic", "strikethrough", "underline"];

/** The marks a single rule would give a card (for the preview of that rule), all its actions together; `archive` is drawn as a dashed outline. */
export function marksOfRule(rule) {
  const marks = { done: false, labels: [], colour: null, format: null };
  for (const { action, params = {} } of actionsOf(rule)) {
    if (action === "set_done") marks.done = true;
    else if (action === "label") marks.labels.push({ text: params.text || "…", tone: params.tone || "neutral" });
    else if (action === "colour") marks.colour = { tone: params.tone || "neutral", mode: params.mode || "fill", ...(params.tone === CUSTOM ? { hex: params.hex ?? "" } : {}) };
    else if (action === "format") marks.format = { title: params.title ?? null, body: params.body ?? null };
    else if (action === "archive") marks.archived = true;
  }
  return marks;
}

/** Whether a rule names a colour of its own that is no colour (the dialog keeps Save off until it is written as #RGB or #RRGGBB). */
export function hasBadColour(rule) {
  const bad = (choice) => choice?.tone === CUSTOM && normaliseHex(choice.hex) === null;
  return actionsOf(rule).some(({ action, params = {} }) => (action === "colour" ? bad(params) : action === "format" && (bad(params.title) || bad(params.body))));
}

/** The colour of a tone or of a custom choice as a CSS value: the theme's variable for a tone, the hex for a custom one (null: nothing to draw). */
export function cssColour({ tone, hex } = {}) {
  if (tone === CUSTOM) return /^#[0-9A-Fa-f]{6}$/.test(hex ?? "") ? hex : null;
  return tone ? `var(--card-tone-${tone})` : null;
}

/** The frame or tint of the rules' colour on an element: its tone as `data-colour-*`, a custom colour as the property `--card-tone`. */
export function applyColour(element, colour) {
  if (colour) {
    element.dataset.colourTone = colour.tone;
    element.dataset.colourMode = colour.mode;
    const own = colour.tone === CUSTOM ? cssColour(colour) : null;
    if (own) element.style.setProperty("--card-tone", own);
    else element.style.removeProperty("--card-tone");
  } else {
    delete element.dataset.colourTone;
    delete element.dataset.colourMode;
    element.style.removeProperty("--card-tone");
  }
}

/** The format of one piece of text (the title or the body of a card): its colour and the effects that are on. `part` is `{tone?, hex?, bold?, …}` or null. */
export function applyFormat(element, part) {
  if (!element) return;
  const effects = EFFECTS.filter((effect) => part?.[effect]);
  if (effects.length) element.dataset.fmt = effects.join(" ");
  else delete element.dataset.fmt;
  const colour = part ? cssColour(part) : null;
  if (colour) {
    element.dataset.fmtColour = "";
    element.style.setProperty("--fmt-colour", colour);
  } else {
    delete element.dataset.fmtColour;
    element.style.removeProperty("--fmt-colour");
  }
}

/**
 * Draw `marks` on a card element made from the board's card template (it has `.task-card__title`, `.task-card__body` and
 * `.task-card__labels`).
 * @param {HTMLElement} card
 * @param {{done?: boolean, labels?: {text: string, tone: string}[], colour?: {tone: string, mode: string, hex?: string} | null, format?: {title?: object | null, body?: object | null} | null, archived?: boolean} | null | undefined} marks
 */
export function applyMarks(card, marks) {
  const m = marks ?? {};
  card.classList.toggle("task-card--done", Boolean(m.done));
  card.classList.toggle("task-card--archived", Boolean(m.archived));
  applyColour(card, m.colour);
  applyFormat(card.querySelector(".task-card__title"), m.format?.title);
  applyFormat(card.querySelector(".task-card__body"), m.format?.body);
  const list = card.querySelector(".task-card__labels");
  if (list) drawLabels(list, m.labels ?? []);
}

/** The tone of a status value or a label on an element (a chip, a dot, a rail field): its tone as `data-tone` and, for a colour of the owner's own, the
 * properties `--card-tone` (the colour) and `--card-tone-ink` (the text colour that reads on the chip's soft fill); the other tones come from the
 * stylesheet. `hex` is only taken while the tone is `custom`. */
export function applyTone(element, { tone, hex } = {}) {
  element.dataset.tone = tone ?? "";
  const own = tone === CUSTOM ? normaliseHex(hex) : null;
  if (!own) {
    element.style.removeProperty("--card-tone");
    element.style.removeProperty("--card-tone-ink");
    return;
  }
  element.style.setProperty("--card-tone", own);
  const surface = typeof getComputedStyle === "function" && document.body ? surfaceColour(document.body) : "#FFFFFF"; // the page the chip's soft fill lies on
  element.style.setProperty("--card-tone-ink", chipInk(own, surface) ?? "");
}

/** The label chips of a card in `list` (hidden while there are none). */
export function drawLabels(list, labels) {
  list.replaceChildren(
    ...labels.map(({ text, tone }) => {
      const chip = document.createElement("li");
      chip.className = "card-label";
      chip.dataset.tone = tone;
      chip.textContent = text;
      return chip;
    }),
  );
  list.hidden = labels.length === 0;
}
