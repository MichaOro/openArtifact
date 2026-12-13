/* The notifications of the page without the DOM: what an event becomes (its text in the page's language, its link), the numbers the
 * personal settings give, and the stack that decides what stands, for how long, and what is only counted ("+N more").
 * components/notifications.js draws it; tests/js/notification-model.test.mjs. Time is passed in as milliseconds, nothing here waits.
 *
 * The stack holds the notifications in the order they arrived. The oldest ones stand (at most `maxVisible`), the others wait and are
 * counted; a box that waits starts its time when it appears, so nothing that was sent is lost unseen. A box that stands has its time of
 * its type; pausing (the pointer or the keyboard is on it) keeps what is left. The numbers of the manifest (`ui/forms/personal.yaml`) are
 * the defaults here: tests/test_personal_settings.py compares them. */

/** The seconds a box of each type stands, when the personal setting is empty. */
export const DEFAULT_SECONDS = { success: 5, info: 5, warning: 8, error: 8 };
/** How many boxes stand at once, when the personal setting is empty. */
export const DEFAULT_MAX_VISIBLE = 4;
const SECONDS_RANGE = [2, 60];
const VISIBLE_RANGE = [1, 10];
/** The most the stack holds (standing and waiting): beyond it the oldest that wait are let go. */
export const MAX_HELD = 100;
/** The longest text of a box; the server cuts at the same number. */
export const TEXT_LIMIT = 200;
/** How long a box takes to fade out. */
export const FADE_MS = 300;
export const TYPES = ["error", "success", "warning", "info"];

const inRange = (value, [low, high]) => Number.isInteger(value) && value >= low && value <= high;

/** The numbers of the personal settings (`GET /api/settings/personal`); an empty or impossible one is the default. */
export function settingsOf(personal) {
  const seconds = {};
  for (const [type, fallback] of Object.entries(DEFAULT_SECONDS)) {
    const value = personal?.[`notification_duration_${type}`];
    seconds[type] = inRange(value, SECONDS_RANGE) ? value : fallback;
  }
  const shown = personal?.notification_max_visible;
  return { seconds, maxVisible: inRange(shown, VISIBLE_RANGE) ? shown : DEFAULT_MAX_VISIBLE };
}

/** The link when it is a path of the application (`/executions`), else `null`: never an address outside it (the server checks the same). */
export function safeLink(link) {
  if (typeof link !== "string" || !link.startsWith("/") || link.startsWith("//") || link.length > 500) return null;
  return /^\/[^\s\\\u0000-\u001f\u007f]*$/.test(link) ? link : null;
}

/** The text of a notification: built from its kind and params in the language of the page (`notifications.<kind>`), else the text the
 * event brings (a kind this page does not know, a message sent freely). `t` is the page's `t`. */
export function textOf(event, t) {
  if (typeof event?.kind === "string" && event.kind && event.kind !== "message") {
    const built = t(`notifications.${event.kind}`, event.params ?? {});
    if (built !== `notifications.${event.kind}`) return built;
  }
  return typeof event?.text === "string" ? event.text : "";
}

/** The box an event of the stream becomes (`{type, text, link}`), or `null` when it is no notification (unknown type, no text). */
export function fromEvent(event, t) {
  if (!event || !TYPES.includes(event.type)) return null;
  const text = textOf(event, t).trim().slice(0, TEXT_LIMIT);
  if (!text) return null;
  return { type: event.type, text, link: safeLink(event.link) };
}

/** The icon of a type: its own symbol, so the colour is never the only sign. */
export function iconOf(type) {
  return { success: "check", info: "info", warning: "alert-triangle", error: "alert-circle" }[type] ?? "info";
}

/** How long a box that goes stays in the page: nothing with reduced motion (it disappears at once), else the fade. */
export function leaveDelay(reducedMotion) {
  return reducedMotion ? 0 : FADE_MS;
}

/** How many cards the overview of the missed notifications lists; the others are counted ("+N more cards"). */
export const MISSED_SHOWN = 20;

/** The page a card's History tab is on (the board opens it); the same path the server puts in the link of a notification of a watched card. */
export const historyLink = (number) => `/?artifact=${encodeURIComponent(number)}&tab=history`;

/**
 * What the overview of the missed notifications shows (`GET /api/notifications/missed`): the cards grouped as the server sends them (newest first),
 * each with its number, its link to the History tab and a sentence for a screen reader, and how many cards the list leaves out. Nothing here is
 * text of a card: the number, the count and the words of the types.
 * @param {{cards?: {number: number, count: number, types: string[]}[]}} data
 * @param {{t: (key: string, variables?: object) => string, plural: (key: string, count: number, variables?: object) => string}} words
 * @returns {{cards: {number: number, count: number, href: string, label: string}[], rest: number, restText: string, numbers: number[]}}
 */
export function missedView(data, { t, plural }) {
  const all = (data?.cards ?? []).filter((card) => Number.isInteger(card?.number) && card.count > 0);
  const shown = all.slice(0, MISSED_SHOWN).map((card) => ({
    number: card.number,
    count: card.count,
    href: historyLink(card.number),
    label: plural("notifications.missed.card", card.count, { number: card.number, types: (card.types ?? []).map((type) => t(`watch.type.${type}`)).join(", ") }),
  }));
  const rest = all.length - shown.length;
  return { cards: shown, rest, restText: rest > 0 ? plural("notifications.missed.more", rest) : "", numbers: all.map((card) => card.number) };
}

export class NotificationStack {
  /** @param {{seconds: Record<string, number>, maxVisible: number}} settings (see `settingsOf`) */
  constructor(settings = settingsOf(null)) {
    this.settings = settings;
    this.items = [];
    this.nextId = 1;
  }

  /** Take new numbers: boxes that stand keep their time and are not taken back; the next ones follow them. */
  setSettings(settings, now) {
    this.settings = settings;
    this.#fill(now);
  }

  /** Put a box (`{type, text, link}`) at the end; returns its id. It stands at once when there is room, else it waits. */
  add(box, now) {
    const id = `n${this.nextId++}`;
    this.items.push({ id, type: box.type, text: box.text, link: box.link ?? null, standing: false, paused: false, remaining: 0, since: 0 });
    this.#fill(now);
    while (this.items.length > MAX_HELD) {
      const waiting = this.items.findIndex((item) => !item.standing);
      if (waiting < 0) break;
      this.items.splice(waiting, 1);
    }
    return id;
  }

  /** The boxes that stand, oldest first. */
  visible() {
    return this.items.filter((item) => item.standing).map(({ id, type, text, link, paused }) => ({ id, type, text, link, paused }));
  }

  /** How many wait: the "+N more" line. */
  more() {
    return this.items.filter((item) => !item.standing).length;
  }

  /** The moment (ms) the first box that runs goes, or `null` when none runs. */
  nextExpiry() {
    const times = this.items.filter((item) => item.standing && !item.paused).map((item) => item.since + item.remaining);
    return times.length ? Math.min(...times) : null;
  }

  /** Let the boxes whose time is over go, and the waiting ones in; returns the boxes that went. */
  tick(now) {
    const gone = this.items.filter((item) => item.standing && !item.paused && item.since + item.remaining <= now);
    if (gone.length) this.items = this.items.filter((item) => !gone.includes(item));
    this.#fill(now);
    return gone.map(({ id, type, text, link }) => ({ id, type, text, link }));
  }

  /** The pointer or the keyboard is on the box: its time stops. */
  pause(id, now) {
    const item = this.items.find((each) => each.id === id && each.standing);
    if (!item) return false;
    if (!item.paused) {
      item.remaining = Math.max(0, item.remaining - (now - item.since));
      item.paused = true;
    }
    return true;
  }

  /** The pointer or the keyboard left the box: what is left of its time runs again. */
  resume(id, now) {
    const item = this.items.find((each) => each.id === id && each.standing);
    if (!item) return false;
    if (item.paused) {
      item.paused = false;
      item.since = now;
    }
    return true;
  }

  /** Remove a box (standing or waiting); false when there is none. A waiting one takes its place. */
  close(id, now = 0) {
    const before = this.items.length;
    this.items = this.items.filter((item) => item.id !== id);
    this.#fill(now);
    return this.items.length < before;
  }

  /** The waiting boxes come in while there is room; each one starts its time now. */
  #fill(now) {
    let standing = this.items.filter((item) => item.standing).length;
    for (const item of this.items) {
      if (standing >= this.settings.maxVisible) break;
      if (item.standing) continue;
      item.standing = true;
      item.since = now;
      item.remaining = (this.settings.seconds[item.type] ?? DEFAULT_SECONDS[item.type] ?? 5) * 1000;
      standing += 1;
    }
  }
}
