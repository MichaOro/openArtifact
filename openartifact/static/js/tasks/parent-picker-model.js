/* The pure part of the parent picker of a card (ADR-011, ADR-091): which cards can be offered as the parent and which of them a typed query keeps.
 * The matching is the one of the board search (board-search-model.js): the number with or without "#", the words of the title, never the body.
 * Pure: tests/js/parent-picker-model.test.mjs. */
import { matches, parseQuery } from "./board-search-model.js";

/**
 * The choices of the list: "No parent" first (it is `sticky`, a search never hides it), then every card in board order except the card itself
 * and everything below it (no cycles).
 * @param {{cards: {id: string, number: number, title: string, status?: string}[], selfId: string, blocked: Set<string>, currentParentId: string|null,
 *   noParentLabel: string, hueOf?: (card: object) => number|string|undefined}} options
 */
export function parentChoices({ cards, selfId, blocked, currentParentId, noParentLabel, hueOf = () => undefined }) {
  return [
    { value: "", label: noParentLabel, selected: !currentParentId, sticky: true },
    ...cards
      .filter((card) => card.id !== selfId && !blocked.has(card.id))
      .map((card) => ({ value: card.id, label: card.title, number: card.number, hue: hueOf(card), selected: card.id === currentParentId })),
  ];
}

/** Whether a choice stays for a plan from `parseQuery` (the list picker calls it for every row). */
export const choiceMatches = (choice, plan) => matches({ number: choice.number, title: choice.label }, plan);

/** The choices a typed query keeps ("No parent" always stays). */
export function filterChoices(choices, query) {
  const plan = parseQuery(query);
  return choices.filter((choice) => choice.sticky || choiceMatches(choice, plan));
}

/** The search of the list picker for this list: the plan parser and the matcher of the board search. */
export const parentSearch = (placeholder, emptyText) => ({ placeholder, emptyText, parse: parseQuery, matches: choiceMatches });
