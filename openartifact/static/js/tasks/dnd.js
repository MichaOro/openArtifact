/* Drag & drop of cards between lanes, built on Pointer Events (mouse, touch, pen).
 *
 *  - Mouse/pen: drag starts after moving a few pixels.
 *  - Touch: the card itself is the handle. A sideways swipe starts the drag at once (cards
 *    move between lanes sideways; CSS gives cards `touch-action: pan-y`, so the browser leaves
 *    horizontal gestures to us). A vertical swipe is a native scroll of the lane. A short
 *    press without moving also picks the card up, for any direction.
 *  - A ghost copy follows the pointer; the original stays as a faded placeholder. The ghost has the shape of the lane under the pointer (card #223): a
 *    full card over an expanded lane, the number icon over a collapsed one; when the pointer crosses a lane border the new shape fades in while the old
 *    one fades out (no fade with prefers-reduced-motion, base.css), and the gap in the lane has that lane's shape (a card, or an icon in its strip).
 *  - The original card moves live to where it would land (also inside its own lane), so
 *    reordering needs no extra indicator; releasing calls onDrop with the new lane and the
 *    task it was placed before.
 *  - Near the board's left/right edge the board auto-scrolls (horizontal snap layout).
 *  - A lane that is sorted by a rule (ADR-107) takes no reordering inside itself: a card dragged within it goes back and the user is told why; a
 *    card dragged into it stands where the rule puts it.
 *  - Pinned cards (ADR-108) are the first block of a lane: a card that is not pinned never opens a place inside it (it lands below the last pin), a
 *    pinned card is placed only inside the pinned block (over the unpinned part of its own lane the drop is refused; in another lane it joins that
 *    lane's pinned block). The rules are `pin-model.js` `dropPlan`.
 *  - Escape or pointercancel aborts without side effects.
 *
 * The controller knows nothing about the API: it only reports the placement. */

import { t } from "../i18n.js";
import { dropPlan } from "./pin-model.js";

const MOUSE_THRESHOLD = 6;
const TOUCH_INTENT_DISTANCE = 8;
const TOUCH_LONG_PRESS_MS = 250;
const EDGE_ZONE = 56;
const EDGE_SPEED = 14;
const LEAVE_MS = 220; // a little longer than the cross-fade of the ghost (--transition-fast)

export class CardDragController {
  /**
   * @param {object} options
   * @param {import("./board.js").Board} options.board
   * @param {(task: object, placement: {status: string, beforeId: string|null, position: number}) => void} options.onDrop
   */
  constructor({ board, onDrop }) {
    this.board = board;
    this.onDrop = onDrop;
    this.pending = null;
    this.drag = null;
    this.justDragged = false;

    const el = board.element;
    // Releasing a dragged card produces a click on it; that must not open the editor.
    el.addEventListener(
      "click",
      (e) => {
        if (this.justDragged) {
          e.stopPropagation();
          e.preventDefault();
        }
      },
      true,
    );
    el.addEventListener("pointerdown", (e) => this.#onPointerDown(e));
    el.addEventListener("contextmenu", (e) => {
      // Long-press on touch devices would otherwise open the browser context menu.
      if ((this.pending || this.drag) && e.target.closest(".task-card")) e.preventDefault();
    });
    document.addEventListener("pointermove", (e) => this.#onPointerMove(e));
    document.addEventListener("pointerup", (e) => this.#onPointerEnd(e, false));
    document.addEventListener("pointercancel", (e) => this.#onPointerEnd(e, true));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && this.drag) {
        e.preventDefault();
        this.#finish(null);
      }
    });
    // Once a drag runs, the page must not scroll under the finger.
    document.addEventListener(
      "touchmove",
      (e) => {
        if (this.drag && e.cancelable) e.preventDefault();
      },
      { passive: false },
    );
  }

  #onPointerDown(event) {
    if (this.pending || this.drag) return;
    if (this.board.reordering) return; // the lanes are being reordered: cards stay where they are (ADR-092)
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const icon = event.target.closest("[data-lane-strip] [data-task-id]"); // the number icon of a card in a collapsed lane: it drags the card
    const card = icon ? this.board.cards.get(icon.dataset.taskId) : event.target.closest(".task-card");
    if (!card || (!icon && event.target.closest("button"))) return;
    if (this.board.locked.has(card.dataset.taskId)) return; // being processed: the system moves it

    this.pending = {
      card,
      icon,
      pointerId: event.pointerId,
      type: event.pointerType,
      startX: event.clientX,
      startY: event.clientY,
      timer: null,
    };
    if (event.pointerType === "touch") {
      this.pending.timer = window.setTimeout(() => {
        if (this.pending) this.#begin(this.pending.startX, this.pending.startY);
      }, TOUCH_LONG_PRESS_MS);
    }
  }

  #onPointerMove(event) {
    if (this.drag) {
      if (event.pointerId === this.drag.pointerId) this.#update(event.clientX, event.clientY);
      return;
    }
    const p = this.pending;
    if (!p || event.pointerId !== p.pointerId) return;
    const distance = Math.hypot(event.clientX - p.startX, event.clientY - p.startY);
    if (p.type === "touch") {
      if (distance <= TOUCH_INTENT_DISTANCE) return;
      const dx = Math.abs(event.clientX - p.startX);
      const dy = Math.abs(event.clientY - p.startY);
      if (dx > dy) this.#begin(event.clientX, event.clientY); // sideways: drag
      else this.#cancelPending(); // vertical: the browser scrolls the lane
    } else if (distance > MOUSE_THRESHOLD) {
      this.#begin(event.clientX, event.clientY);
    }
  }

  #onPointerEnd(event, cancelled) {
    if (this.drag) {
      if (event.pointerId !== this.drag.pointerId) return;
      this.#finish(cancelled ? null : this.#laneAt(event.clientX, event.clientY));
    } else if (this.pending && event.pointerId === this.pending.pointerId) {
      this.#cancelPending();
    }
  }

  #cancelPending() {
    if (this.pending?.timer) window.clearTimeout(this.pending.timer);
    this.pending = null;
  }

  #begin(x, y) {
    const { card, icon, pointerId } = this.pending;
    this.#cancelPending();
    const task = this.board.taskOf(card);
    if (!task) return;

    const shown = icon ?? card; // what the user holds: the card, or its icon in a collapsed lane
    const rect = shown.getBoundingClientRect();
    const cardTemplate = card.cloneNode(true); // the card as it is now: the ghost over an expanded lane is made from it
    const ghost = icon ? this.#iconGhost(icon) : this.#cardGhost(cardTemplate, rect.width);
    document.body.append(ghost);

    card.classList.add("task-card--placeholder");
    icon?.classList.add("task-card--placeholder");
    document.body.classList.add("is-dragging");
    try {
      (icon ?? card).setPointerCapture(pointerId);
    } catch {
      /* the pointer may already be gone */
    }

    this.drag = {
      card,
      icon,
      task,
      origin: { parent: card.parentElement, next: card.nextElementSibling },
      ghost,
      shape: icon ? "icon" : "card",
      iconStatus: icon ? task.lane_id : null, // the lane whose strip the icon ghost was made from
      cardTemplate,
      offsets: { [icon ? "icon" : "card"]: { x: x - rect.left, y: y - rect.top } }, // where the pointer holds each shape
      pointerId,
      x,
      y,
      hoverLane: null,
      raf: requestAnimationFrame(() => this.#tick()),
    };
    this.#update(x, y);
  }

  #update(x, y) {
    const d = this.drag;
    d.x = x;
    d.y = y;

    const lane = this.#laneAt(x, y);
    this.#reposition(lane, y);
    this.#follow(lane);
    this.#place(d.ghost, d.offsets[d.shape]);
    const target = lane && lane.dataset.lane !== d.task.lane_id ? lane : null;
    if (target !== d.hoverLane) {
      d.hoverLane?.classList.remove("lane--drop-target");
      target?.classList.add("lane--drop-target");
      d.hoverLane = target;
    }
  }

  #place(ghost, offset) {
    const d = this.drag;
    ghost.style.transform = `translate3d(${d.x - offset.x}px, ${d.y - offset.y}px, 0) rotate(1.2deg)`;
  }

  /** The ghost for the card: a clone of the card, as wide as a card of the lane it is over. */
  #cardGhost(template, width) {
    const ghost = this.#ghostOf(template);
    ghost.style.width = `${width}px`;
    return ghost;
  }

  /** The ghost for the icon: a clone of the card's icon in a strip (it takes its size and colour from its list and lane, the ghost lives in the body). */
  #iconGhost(entry) {
    const ghost = this.#ghostOf(entry);
    ghost.style.width = `${entry.getBoundingClientRect().width}px`;
    const strip = getComputedStyle(entry.parentElement);
    for (const name of ["--id-cols", "--id-rows"]) ghost.style.setProperty(name, strip.getPropertyValue(name));
    ghost.style.setProperty("--lane-color", getComputedStyle(entry.closest("[data-lane]")).getPropertyValue("--lane-color"));
    return ghost;
  }

  #ghostOf(source) {
    const ghost = source.cloneNode(true);
    ghost.removeAttribute("data-task-id");
    ghost.removeAttribute("tabindex");
    ghost.setAttribute("aria-hidden", "true");
    ghost.classList.remove("task-card--placeholder");
    ghost.classList.add("task-card--ghost");
    return ghost;
  }

  /** The width a card has in an expanded lane: the card itself where it stands now, else the room of the lane's list. */
  #cardWidth(lane) {
    const d = this.drag;
    const own = d.card.getBoundingClientRect().width;
    if (own > 0 && d.card.closest("[data-lane]") === lane) return own;
    const list = lane.querySelector(".lane__cards");
    const style = getComputedStyle(list);
    return list.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  }

  /** Give the ghost the shape of the lane under the pointer: the card over an expanded lane, the icon over a collapsed one. The new shape fades in
   * and the old one fades out (the CSS: none with reduced motion). */
  #follow(lane) {
    const d = this.drag;
    if (!lane) return; // outside the lanes the ghost keeps its shape
    const status = lane.dataset.lane; // the lane's id
    let next;
    let shape;
    if (this.board.isCollapsed(status)) {
      if (d.shape === "icon" && d.iconStatus === status) return;
      const entry = [...lane.querySelector("[data-lane-strip]").children].find((e) => e.dataset.taskId === d.task.id); // the gap of the card in this strip
      if (!entry) return;
      shape = "icon";
      next = this.#iconGhost(entry);
      d.iconStatus = status;
    } else {
      if (d.shape === "card") return;
      shape = "card";
      next = this.#cardGhost(d.cardTemplate, this.#cardWidth(lane));
    }
    const previous = d.ghost;
    d.shape = shape;
    d.ghost = next;
    next.classList.add("task-card--ghost-in"); // starts transparent and fades in
    document.body.append(next);
    const box = next.getBoundingClientRect();
    d.offsets[shape] ??= shape === "icon" ? { x: box.width / 2, y: box.height / 2 } : { x: Math.min(box.width / 2, 28), y: Math.min(box.height / 2, 18) };
    this.#place(next, d.offsets[shape]);
    void next.offsetWidth; // the transition needs the transparent start to have been drawn
    next.classList.remove("task-card--ghost-in");
    previous.classList.replace("task-card--ghost", "task-card--ghost-out");
    (d.leaving ??= new Set()).add(previous);
    window.setTimeout(() => {
      previous.remove();
      d.leaving.delete(previous);
    }, LEAVE_MS);
  }

  /** Redraw the strips of the collapsed lanes and show the gap of the dragged card in its strip, as faded as a card's placeholder. */
  #refreshStrips(d = this.drag) {
    this.board.refreshStrips();
    for (const entry of this.board.element.querySelectorAll("[data-lane-strip] [data-task-id]")) {
      entry.classList.toggle("task-card--placeholder", entry.dataset.taskId === d.task.id);
    }
  }

  /** Move the original card to where a drop at (lane, y) would put it. */
  #reposition(lane, y) {
    const d = this.drag;
    if (!lane) {
      d.refused = null;
      this.#restore();
      return;
    }
    const list = lane.querySelector(".lane__cards");
    const status = lane.dataset.lane; // the lane's id
    const others = [...list.children].filter((c) => c !== d.card);
    // over a collapsed lane (its own or another) the pointer is read on the icons, and the real card moves (the strip follows it)
    const reference = this.board.isCollapsed(status)
      ? this.board.cards.get(
          [...this.board.lanes.get(status).strip.children]
            .filter((e) => e.dataset.taskId !== d.task.id)
            .find((e) => {
              const r = e.getBoundingClientRect();
              return y < r.top + r.height / 2;
            })?.dataset.taskId,
        )
      : others.find((c) => {
          const r = c.getBoundingClientRect();
          return y < r.top + r.height / 2;
        });
    const plan = dropPlan({
      items: others.map((c) => this.board.taskOf(c)),
      dragged: d.task,
      wanted: reference ? others.indexOf(reference) : others.length,
      sameLane: status === d.task.lane_id,
      sorted: this.board.isSorted(status),
    });
    d.refused = plan.refuse ? plan.reason : null;
    if (plan.refuse) {
      this.#restore(); // no reordering inside a sorted lane, no way out of the pinned block
      return;
    }
    if (plan.byRule) {
      const placed = this.board.ruleReference(status, d.task) ?? null; // where the rule puts the card, whatever the pointer says
      if (d.card.parentElement !== list || d.card.nextElementSibling !== placed) list.insertBefore(d.card, placed);
      this.#refreshStrips(d);
      return;
    }
    const next = others[plan.index] ?? null; // never a place inside the pinned block for a card that is not pinned
    if (d.card.parentElement === list && d.card.nextElementSibling === next) return;
    list.insertBefore(d.card, next);
    this.#refreshStrips(d);
  }

  /** Put the dragged card back where it came from. */
  #restore(d = this.drag) {
    const { card, origin } = d;
    const next = origin.next?.parentElement === origin.parent ? origin.next : null;
    if (card.parentElement === origin.parent && card.nextElementSibling === next) return;
    origin.parent.insertBefore(card, next);
    this.#refreshStrips(d);
  }

  /** Auto-scroll: the board sideways near its left/right edge, a lane list near its top/bottom. */
  #tick() {
    const d = this.drag;
    if (!d) return;
    const board = this.board.element;
    let scrolled = false;
    if (board.scrollWidth > board.clientWidth) {
      const rect = board.getBoundingClientRect();
      if (d.x < rect.left + EDGE_ZONE) {
        board.scrollLeft -= EDGE_SPEED;
        scrolled = true;
      } else if (d.x > rect.right - EDGE_ZONE) {
        board.scrollLeft += EDGE_SPEED;
        scrolled = true;
      }
    }
    const list = this.#laneAt(d.x, d.y)?.querySelector(".lane__cards");
    if (list && list.scrollHeight > list.clientHeight) {
      const rect = list.getBoundingClientRect();
      if (d.y < rect.top + EDGE_ZONE) {
        list.scrollTop -= EDGE_SPEED;
        scrolled = true;
      } else if (d.y > rect.bottom - EDGE_ZONE) {
        list.scrollTop += EDGE_SPEED;
        scrolled = true;
      }
    }
    if (scrolled) this.#update(d.x, d.y); // what is under the pointer may have changed
    d.raf = requestAnimationFrame(() => this.#tick());
  }

  #laneAt(x, y) {
    return document.elementFromPoint(x, y)?.closest("[data-lane]") ?? null;
  }

  /** End the drag; `lane` is the drop target or null to abort. */
  #finish(lane) {
    const d = this.drag;
    this.drag = null;
    cancelAnimationFrame(d.raf);
    d.ghost.remove();
    for (const leaving of d.leaving ?? []) leaving.remove();
    d.hoverLane?.classList.remove("lane--drop-target");
    d.card.classList.remove("task-card--placeholder");
    d.icon?.classList.remove("task-card--placeholder");
    for (const entry of this.board.element.querySelectorAll("[data-lane-strip] .task-card--placeholder")) entry.classList.remove("task-card--placeholder");
    document.body.classList.remove("is-dragging");
    try {
      (d.icon ?? d.card).releasePointerCapture(d.pointerId);
    } catch {
      /* already released */
    }
    this.justDragged = true;
    window.setTimeout(() => (this.justDragged = false), 0);

    if (!lane) {
      this.#restore(d); // aborted: Escape, pointercancel or dropped outside
      return;
    }
    const status = lane.dataset.lane; // the lane's id
    if (d.refused) {
      this.#restore(d);
      this.board.showError(
        d.refused === "pinned" ? t("pin.drag_refused") : t("sort.drag_refused", { rule: this.board.sortSummary(status) }),
      );
      return;
    }
    if (this.board.isSorted(status) && !d.task.pinned) {
      this.onDrop(d.task, { status, beforeId: undefined, position: this.board.landingPosition(status, d.task) }); // the rule decides where it stands
      return;
    }
    const next = d.card.nextElementSibling;
    const unchanged =
      status === d.task.lane_id && d.card.parentElement === d.origin.parent && next === d.origin.next;
    if (unchanged) return;
    this.onDrop(d.task, {
      status,
      beforeId: next?.dataset.taskId ?? null,
      position: this.board.positionAround(d.card),
    });
  }
}
