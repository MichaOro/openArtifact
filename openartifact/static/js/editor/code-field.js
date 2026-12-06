/* What a code field is made of besides its text area (setting type `code`): line numbers that scroll with the text, an underline layer behind the text for the
 * position of a syntax problem, a field that grows with its lines up to a share of the window and a window that is as wide as the longest line needs
 * (the node dialog takes `--code-ch` from here, editor.css), and, where the setting has a syntax (the manifest's `syntax`), the button *Check syntax* with the
 * note about its answer. The pure parts are code-syntax-model.js; the check itself is the server's (POST /api/node-types/syntax-check, graph/syntax_checks.py).
 *
 * The text area stays the control: its value, its label, its saving and its keys are the control's own (setting-controls.js). The underline layer holds a copy
 * of the text only while there is a mark, in colourless text with the underline on the marked range, so it lies behind the real text exactly. */
import { icon } from "../components/icons.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { fitRows, longestLine, maxRowsFor, noteOf, rangeOf } from "./code-syntax-model.js";

function make(tag, className, text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

const NOTE_ICONS = { ok: "check", error: "x", info: "info" };

export class CodeField {
  /**
   * @param {HTMLTextAreaElement} area the control's text area (already in the page's tree, or about to be: it is replaced by the frame)
   * @param {{language: string, by?: string, languages?: string[]}|null} syntax the setting's `syntax` with the language its text is checked as now
   *   (`language`); null: no check, no button
   */
  constructor(area, syntax) {
    this.area = area;
    this.syntax = syntax;
    this.gutter = make("div", "code-field__gutter");
    this.gutter.setAttribute("aria-hidden", "true");
    this.numbers = make("div", "code-field__numbers");
    this.gutter.append(this.numbers);
    this.marks = make("div", "code-field__marks");
    this.marks.setAttribute("aria-hidden", "true");
    const stack = make("div", "code-field__stack");
    this.frame = make("div", "code-field");
    area.replaceWith(this.frame);
    stack.append(this.marks, area);
    this.frame.append(this.gutter, stack);
    this.lines = 0;
    this.width = -1;
    area.addEventListener("input", () => {
      this.update();
      this.clearMark();
      this.note?.classList.add("is-stale"); // the answer was for the text before this change
    });
    area.addEventListener("scroll", () => this.sync());
    area.addEventListener("focusout", () => this.fitWidth());
    if (typeof ResizeObserver === "function") new ResizeObserver(() => this.attached()).observe(area);
    this.update();
  }

  /** The language the text is checked as at this moment: what the node's language setting shows now (a choice that is still being saved counts), else
   * the language the field was made with. */
  language() {
    const by = this.syntax?.by;
    const chosen = by ? (this.area.closest(".ge-settings") ?? document).querySelector(`[data-focus-key="setting-${by}"]`)?.value : null;
    const known = this.syntax?.languages;
    return chosen && (!known || known.includes(chosen)) ? chosen : (this.syntax?.language ?? null);
  }

  /** The element the control puts in its place: the tools under the field (null without a check). */
  tools() {
    if (!this.syntax) return null;
    const bar = make("div", "code-field__tools");
    this.button = make("button", "button button--ghost button--sm code-field__check");
    this.button.type = "button";
    this.button.append(icon("check"), document.createTextNode(t("editor.code_syntax.check")));
    this.button.addEventListener("click", () => this.check());
    this.note = make("p", "code-field__note");
    this.note.id = `${this.area.id || "code"}-syntax-note`;
    this.note.setAttribute("role", "status");
    this.note.hidden = true;
    this.area.setAttribute("aria-describedby", [this.area.getAttribute("aria-describedby"), this.note.id].filter(Boolean).join(" "));
    bar.append(this.button, this.note);
    return bar;
  }

  /** The window's width and the field's height once the field is in the page (its size is known then) and whenever its size changes. */
  attached() {
    this.grow();
    this.fitWidth();
    this.sync();
  }

  /** Line numbers and height after a change of the text. */
  update() {
    const lines = this.area.value.split("\n").length;
    if (lines !== this.lines) {
      this.lines = lines;
      this.numbers.textContent = Array.from({ length: lines }, (_, i) => String(i + 1)).join("\n");
      this.gutter.style.setProperty("--digits", String(String(lines).length));
    }
    this.grow();
  }

  /** The field has a row for each line, between its least and what the window allows; a field the user dragged to a height of his own keeps it. */
  grow() {
    if (this.area.style.height) return;
    const lineHeight = Number.parseFloat(getComputedStyle(this.area).lineHeight);
    const rows = fitRows(this.area.value, maxRowsFor(window.innerHeight, lineHeight));
    if (this.area.rows !== rows) this.area.rows = rows;
  }

  /** The dialog is as wide as the longest line needs (editor.css reads the number); only the dialog of a node asks for it. */
  fitWidth() {
    const dialog = this.area.closest("dialog");
    if (!dialog) return;
    const width = longestLine(this.area.value);
    if (width === this.width) return;
    this.width = width;
    dialog.style.setProperty("--code-ch", String(width));
  }

  /** The numbers and the underline layer follow the text area's scroll. */
  sync() {
    this.numbers.style.transform = `translateY(${-this.area.scrollTop}px)`;
    this.marks.scrollTop = this.area.scrollTop;
    this.marks.scrollLeft = this.area.scrollLeft;
  }

  /** Underline a range of the text (an empty range is a mark of two spaces at that position, under the line's end). */
  mark(range) {
    const text = this.area.value;
    const mark = make("mark", "code-field__mark", range.end > range.start ? text.slice(range.start, range.end) : "  ");
    this.marks.replaceChildren(text.slice(0, range.start), mark, text.slice(range.end));
    this.sync();
  }

  clearMark() {
    if (this.marks.firstChild) this.marks.replaceChildren();
  }

  /** The text of the field is the answer of the server's check: the note under the field and, for an error with a line, the underline. */
  show(result) {
    const note = noteOf(result);
    this.note.replaceChildren(icon(NOTE_ICONS[note.level], "code-field__note-icon"), document.createTextNode(note.text));
    this.note.dataset.level = note.level;
    this.note.classList.remove("is-stale");
    this.note.hidden = false;
    this.clearMark();
    const range = rangeOf(this.area.value, result);
    if (range) {
      this.mark(range);
      this.reveal(range.line);
    }
  }

  /** Scroll the field so that the line is in view (in the middle when it was not). */
  reveal(line) {
    const lineHeight = Number.parseFloat(getComputedStyle(this.area).lineHeight);
    if (!(lineHeight > 0)) return;
    const top = (line - 1) * lineHeight;
    if (top < this.area.scrollTop || top + lineHeight > this.area.scrollTop + this.area.clientHeight) {
      this.area.scrollTop = Math.max(0, top - this.area.clientHeight / 2);
      this.sync();
    }
  }

  async check() {
    const text = this.area.value;
    this.button.disabled = true;
    this.note.hidden = false;
    this.note.dataset.level = "info";
    this.note.classList.remove("is-stale");
    this.note.replaceChildren(document.createTextNode(t("editor.code_syntax.checking")));
    let result;
    try {
      result = await request("/api/node-types/syntax-check", { method: "POST", body: JSON.stringify({ language: this.language(), text }) });
    } catch (error) {
      result = { status: "not_checked", message: error.message };
    } finally {
      this.button.disabled = false;
    }
    if (this.area.value !== text) {
      this.show({ ...result, line: null }); // typed while the answer was on its way: it is about the earlier text, so no underline
      this.note.classList.add("is-stale");
      return;
    }
    this.show(result);
  }
}
