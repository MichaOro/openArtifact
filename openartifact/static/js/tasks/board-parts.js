/* The parts of the board's slots (ADR-131, addendum 27): the ids of the six slots, the keys of the built-in parts in the order of the server's
 * regions (openartifact/ui/regions/board.py; tests/test_board_slots.py compares them) and `planParts`, which plans a slot ONCE per page.
 *
 * The board draws many cards, so a part never costs an import per card: the page plans each slot when it loads (a foreign module is imported
 * once, here) and the plan holds plain functions that the board calls per card, per lane or per click. Without a manifest (distribution 0 alone)
 * nothing is imported and the plan is the built-in parts. This file is also the module the server names for the built-in parts of the four client
 * slots (nothing is drawn by the server for them). */
import { runSlot } from "../registry.js";

export const TOOLBAR_SLOT = "openartifact.board.toolbar";
export const MENU_SLOT = "openartifact.board.menu";
export const CARD_PARTS_SLOT = "openartifact.board.card-parts";
export const CARD_ACTIONS_SLOT = "openartifact.board.card-actions";
export const LANE_TOOLS_SLOT = "openartifact.board.lane-tools";

export const BUILTIN_TOOLBAR = ["search", "add-lane", "menu"];
export const BUILTIN_MENU = ["fields", "reorder-lanes", "archive", "settings"];
export const BUILTIN_CARD_PARTS = ["chips", "marks"];
export const BUILTIN_CARD_ACTIONS = ["delete"];
export const BUILTIN_LANE_TOOLS = ["rename", "settings", "delete"];

/**
 * Plan a slot once: what runs, in order. A built-in part is `{key, foreign: false, fn: null}` (the page does what it always did); a foreign part is
 * `{key, foreign: true, fn}` where `fn` is what its module returned when it is a function (otherwise null). A module that does not load is left out
 * (`runSlot` logs it); a built-in the layout hides is not in the plan.
 * @param {string} slot
 * @param {string[]} keys the built-in keys of the slot
 * @param {object} ctx the facade of the slot (`board`, `t`, ...)
 * @param {object|null} [manifest] the parsed manifest (by default the page's own)
 * @returns {Promise<{key: string, foreign: boolean, fn: Function|null}[]>}
 */
export async function planParts(slot, keys, ctx = {}, manifest = undefined) {
  const builtins = Object.fromEntries(keys.map((key) => [key, () => null]));
  const options = manifest === undefined ? { builtins, ctx } : { builtins, ctx, manifest };
  const results = await runSlot(slot, options);
  return results.filter((part) => !part.failed).map((part) => ({ key: part.key, foreign: part.foreign, fn: part.foreign && typeof part.value === "function" ? part.value : null }));
}

/** Whether the plan runs the built-in part `key` (a hidden part is not in it). A page that has no plan yet runs all of them. */
export function shows(parts, key) {
  return parts === null || parts.some((part) => part.key === key && !part.foreign);
}

/** The functions of the foreign parts, in the order of the plan. */
export function foreignFns(parts) {
  return (parts ?? []).filter((part) => part.foreign && part.fn).map((part) => part.fn);
}

/**
 * The items of a menu in the order of the plan: a built-in part gives its item by `own[key](...)` (null: none), a foreign one what its function
 * returns (an item, an array of items or null; an item has a `label` and an `onSelect`). A foreign part that throws gives none: the menu still opens.
 * @param {string} slot for the log
 * @param {{key: string, foreign: boolean, fn: Function|null}[]|null} parts the plan, or null for every built-in part in `own`'s order
 * @param {Object<string, Function>} own the built-in items by key
 * @param {...*} args what the foreign functions are called with
 */
export function menuItems(slot, parts, own, ...args) {
  const plan = parts ?? Object.keys(own).map((key) => ({ key, foreign: false, fn: null }));
  const items = [];
  for (const part of plan) {
    if (!part.foreign) {
      const item = own[part.key]?.();
      if (item) items.push(item);
      continue;
    }
    if (!part.fn) continue;
    try {
      const given = part.fn(...args);
      for (const item of Array.isArray(given) ? given : [given]) {
        if (item && typeof item.onSelect === "function" && typeof item.label === "string") items.push(item);
      }
    } catch (problem) {
      console.error(`${slot}: a part failed and is skipped`, problem);
    }
  }
  return items;
}

/**
 * What the foreign parts of `openartifact.board.card-parts` answer for a card: the chips (`{text, tone?, hex?, title?}`), in the order of the plan. A part
 * that throws gives none (it is logged) and an answer that is no chip is left out. The board draws these chips and the render key stamps them.
 * @param {Function[]} fns `foreignFns` of the plan
 * @param {object} task
 * @param {Element} card passed to the parts as the second argument
 */
export function cardChipsOf(fns, task, card) {
  const chips = [];
  for (const part of fns) {
    let given;
    try {
      given = part(task, card);
    } catch (problem) {
      console.error("openartifact.board.card-parts: a part failed and is skipped for this card", problem);
      continue;
    }
    for (const chip of Array.isArray(given) ? given : [given]) {
      if (chip && typeof chip.text === "string") chips.push(chip);
    }
  }
  return chips;
}

/** What the foreign parts of `openartifact.board.card-actions` answer for a card: the actions (`{icon?, label?, run}`), as `cardChipsOf` gives the chips. */
export function cardActionsOf(fns, task) {
  const actions = [];
  for (const part of fns) {
    let action;
    try {
      action = part(task);
    } catch (problem) {
      console.error("openartifact.board.card-actions: a part failed and is skipped for this card", problem);
      continue;
    }
    if (action && typeof action.run === "function") actions.push(action);
  }
  return actions;
}

/**
 * The stamp of what the foreign parts answer for a card, for the render key (card-render-key.js): the chips with what is drawn of them, the actions with
 * their icon and label (not their `run`, which is a new function each time). Null when no part is foreign: nothing is asked then.
 * @param {{cardFns: Function[], actionFns: Function[]}} parts the board's `parts`
 */
export function foreignStamp(parts, task, card) {
  if (!parts.cardFns.length && !parts.actionFns.length) return null;
  return JSON.stringify([
    cardChipsOf(parts.cardFns, task, card).map((chip) => [chip.text, chip.tone ?? null, chip.hex ?? null, chip.title ?? null]),
    cardActionsOf(parts.actionFns, task).map((action) => [action.icon ?? null, action.label ?? null]),
  ]);
}
