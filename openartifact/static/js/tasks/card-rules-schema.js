/* The rule schema of the card rules (ADR-071) as the rule builder takes it: the server's fields and actions
 * (`GET /api/rules/schemas/lane` and `/board`) with their texts from the dictionary, the settings of the actions that have
 * some (a label's text and tone, a colour's tone and mode) and, for the board, its lanes as the choices of the field
 * "Lane". Without a DOM, so it is tested alone. */
import { CUSTOM, EFFECTS, TONES } from "./card-marks.js";
import { actionsOf, lackOf } from "../components/rule-model.js";
import { t } from "../i18n.js";

const keyOf = (fieldKey) => fieldKey.replace(/\.$/, "").replace(/\./g, "_");
const toneOptions = () => TONES.map((tone) => ({ value: tone, label: t(`cards_rules.tone.${tone}`) }));
const START_HEX = "#2E7D32"; // what the custom colour starts with: a colour to change, never an empty field

/** The title or the body of a card in a Format rule: the colour (as it is, a tone or one's own) and the effects. */
const formatPart = (key) => ({
  key,
  kind: "format",
  label: t(`cards_rules.format.${key}`),
  colourLabel: t("cards_rules.format.colour"),
  hexLabel: t("cards_rules.param.hex"),
  hint: t("cards_rules.param.hex_hint"),
  colours: [{ value: "", label: t("cards_rules.format.unchanged") }, ...toneOptions(), { value: CUSTOM, label: t("cards_rules.tone.custom") }],
  effects: EFFECTS.map((effect) => ({ key: effect, label: t(`cards_rules.format.${effect}`) })),
});

/** What a lane can mean (ADR-109): the usual columns of a board. */
export const PHASES = ["backlog", "in_progress", "done"];

/** What a rule's *Labels* action does with one label (a label that is not named is kept), and with all the others. */
const LABEL_EFFECTS = ["add", "remove", "keep"];
const OTHERS = ["keep", "remove"];
/** The most actions (*Then* rows) of one rule (the server's `MAX_ACTIONS`). */
export const MAX_ACTIONS = 6;
/** The actions that are carried out on a card at a moment (the server's `ACTING`): a rule with *Notify* is executed when one of them is. */
const ACTING = ["archive", "delete", "move", "set_state", "labels"];
/** The actions that may be given more than once in a rule (several marks); the others would contradict themselves. */
const REPEATABLE = ["label", "unmark"];

/** The settings each action takes, with their defaults (what a new rule of that action starts with). `defaults` and `params` may be functions of the
 * board's `{states, labels}` (the choices of a rule that sets a state or labels are the board's own values). */
const PARAMS = {
  phase: {
    defaults: { phase: "done" },
    params: () => [{ key: "phase", kind: "choice", label: t("cards_rules.param.phase"), options: PHASES.map((p) => ({ value: p, label: t(`cards_rules.phase.${p}`) })) }],
    detail: (params) => (PHASES.includes(params?.phase) ? t(`cards_rules.phase.${params.phase}`) : ""),
  },
  set_state: {
    defaults: ({ states }) => ({ state: states?.states?.find((s) => s.is_default)?.id ?? states?.states?.[0]?.id ?? "" }),
    params: ({ states }) => [{ key: "state", kind: "choice", label: states?.title || t("cards_rules.field.state"), options: (states?.states ?? []).map((s) => ({ value: s.id, label: s.name })) }],
    detail: (params, { states }) => states?.states?.find((s) => s.id === params?.state)?.name ?? "",
    problem: (params, { states }) => (states && !states.states.some((s) => s.id === params?.state) ? t("cards_rules.state_missing") : null),
  },
  labels: {
    // the matrix (ADR-071 addendum 8): per label Add / Remove / Keep (a label that is not in the map is kept) and what happens to all the others
    defaults: { labels: {}, others: "keep" },
    params: ({ labels }) => [
      {
        key: "labels",
        kind: "label-effects",
        label: t("cards_rules.param.labels"),
        empty: t("cards_rules.no_labels_defined"),
        effects: LABEL_EFFECTS.map((effect) => ({ value: effect, label: t(`cards_rules.labels.${effect}`) })),
        options: (labels?.labels ?? []).map((l) => ({ value: l.id, label: l.name })),
      },
      { key: "others", kind: "radio", label: t("cards_rules.labels.others"), options: OTHERS.map((value) => ({ value, label: t(`cards_rules.labels.${value}`) })) },
    ],
    detail: (params, { labels }) => {
      const nameOf = (id) => labels?.labels?.find((l) => l.id === id)?.name;
      const named = (effect) => Object.entries(params?.labels ?? {}).filter(([, v]) => v === effect).map(([id]) => nameOf(id)).filter(Boolean);
      const added = named("add").map((n) => `+ ${n}`);
      const removed = named("remove").map((n) => `− ${n}`);
      if (!added.length && !removed.length && params?.others === "remove") return t("cards_rules.detail.labels_clear");
      return [...added, ...removed, params?.others === "remove" ? t("cards_rules.detail.others_removed") : t("cards_rules.detail.others_stay")].join(", ");
    },
    problem: (params, { labels }) => {
      const known = new Set((labels?.labels ?? []).map((l) => l.id));
      const named = Object.keys(params?.labels ?? {});
      if (labels && named.some((id) => !known.has(id))) return t("cards_rules.labels_missing");
      return named.length || params?.others === "remove" ? null : t("cards_rules.labels_no_effect");
    },
  },
  move: {
    // the lane a rule moves the card to (card #369): by id, never the rule's own lane (a lane's rule cannot name it; it is refused when saved)
    defaults: ({ lanes, own }) => ({ lane_id: (lanes ?? []).find((l) => l.id !== own)?.id ?? "" }),
    params: ({ lanes, own }) => [{ key: "lane_id", kind: "choice", label: t("cards_rules.param.lane"), options: (lanes ?? []).filter((l) => l.id !== own).map((l) => ({ value: l.id, label: l.title })) }],
    detail: (params, { lanes }) => lanes?.find((l) => l.id === params?.lane_id)?.title ?? "",
    problem: (params, { lanes, own }) => (lanes?.length && !lanes.some((l) => l.id === params?.lane_id && l.id !== own) ? t("cards_rules.move_lane_missing") : null),
  },
  unmark: {
    // the text is free (it may name a mark no rule gives yet) with the texts the other rules give as suggestions
    defaults: { text: "" },
    params: ({ marks }) => [{ key: "text", kind: "suggest", label: t("cards_rules.param.unmark_text"), max: 24, suggestions: () => (marks ? marks() : []) }],
    detail: (params) => params?.text ?? "",
    problem: (params) => (String(params?.text ?? "").trim() ? null : t("cards_rules.unmark_text_missing")),
  },
  label: {
    defaults: { text: "", tone: "blue" },
    params: () => [
      { key: "text", kind: "text", label: t("cards_rules.param.text"), max: 24 },
      { key: "tone", kind: "choice", label: t("cards_rules.param.tone"), options: toneOptions() },
    ],
  },
  colour: {
    defaults: { tone: "green", mode: "fill" },
    params: () => [
      {
        key: "tone",
        kind: "choice",
        label: t("cards_rules.param.tone"),
        options: [...toneOptions(), { value: CUSTOM, label: t("cards_rules.tone.custom") }],
        startColour: { when: CUSTOM, key: "hex", value: START_HEX }, // Custom reveals the colour field, the other tones drop it
      },
      { key: "hex", kind: "colour", label: t("cards_rules.param.hex"), hint: t("cards_rules.param.hex_hint"), showWhen: { tone: CUSTOM } },
      {
        key: "mode",
        kind: "choice",
        label: t("cards_rules.param.mode"),
        options: [
          { value: "fill", label: t("cards_rules.mode.fill") },
          { value: "border", label: t("cards_rules.mode.border") },
        ],
      },
    ],
  },
  format: {
    defaults: { title: { bold: true } },
    params: () => [formatPart("title"), formatPart("body")],
  },
};

/**
 * @param {{fields: object[], consequences: {key: string, available: boolean}[]}} server the schema of the purpose
 * @param {{lanes?: {id: string, title: string}[], own?: string | null, scope?: "lane" | "board", states?: {title: string, states: {id: string, name: string}[]}, marks?: () => string[]}} [options]
 *   the board's lanes (for the field "Lane" of the board's rules); `scope` turns on the choice "Always" / "Only when…" (a rule without a
 *   condition holds for every card); `states` the values of the card state (ADR-097) for the field of that name: its label is the title the
 *   board gave the field, its options the values by id (so a rename changes no rule); `labels` the labels (ADR-098) for the field *Label*, the
 *   same way; `marks` the texts of the marks the other rules give (the suggestions of *Remove a mark*), read when the list is opened
 */
export function buildSchema(server, { lanes = [], own = null, scope = null, states = null, labels = null, marks = null } = {}) {
  const board = { states, labels, marks, lanes, own };
  const of = (value) => (typeof value === "function" ? value(board) : value);
  return {
    lanes, // the board's lanes and, for a lane's rules, the lane they belong to: what *Move card to lane* chooses from
    own,
    multipleActions: true, // a card rule has one to six *Then* actions (the retention rules have two at most, the guards keep one)
    maxActions: MAX_ACTIONS,
    marks,
    ...(scope ? { always: { label: t(`cards_rules.always_${scope}`) } } : {}),
    actions: server.consequences
      .filter((c) => c.available)
      .map((c) => ({
        key: c.key,
        label: t(`cards_rules.action.${c.key}`),
        phrase: t(`cards_rules.phrase.${c.key}`),
        effect: c.key === "delete" ? "deletes" : c.key === "archive" ? "hides" : "",
        once: !REPEATABLE.includes(c.key), // two of these in one rule would contradict each other
        legacy: Boolean(c.legacy), // offered only on the rule that already has it (Set card as done, replaced by Format)
        help: c.key === "notify" ? t("cards_rules.help.notify") : undefined, // the tooltip of the choice
        needsAlso: c.key === "notify" ? ACTING : undefined, // it tells that the rule was executed: one of these has to be
        needsAlsoText: c.key === "notify" ? t("cards_rules.notify_needs_action") : undefined,
        startsOff: c.key === "delete", // a rule that deletes starts switched off (ADR-071)
        needsCondition: c.key === "delete", // ... and names what it deletes: it is never "always"
        defaults: of(PARAMS[c.key]?.defaults),
        params: PARAMS[c.key]?.params(board),
        detail: PARAMS[c.key]?.detail ? (params) => PARAMS[c.key].detail(params, board) : undefined, // "Always: Lane meaning: Done"
        problem: PARAMS[c.key]?.problem ? (params) => PARAMS[c.key].problem(params, board) : undefined, // a state or label that is not there any more
      })),
    fields: server.fields.map((f) => {
      const field = {
        key: f.key,
        prefix: f.prefix ?? undefined,
        kind: f.key === "lane" ? "choice" : f.kind,
        label: f.key === "state" && states?.title ? states.title : t(`cards_rules.field.${keyOf(f.key)}`),
        minimum: f.minimum,
        units: f.units,
        default: f.kind === "duration" ? 604800 : 0,
        options:
          f.key === "lane"
            ? lanes.map((l) => ({ value: l.id, label: l.title }))
            : f.key === "state"
              ? (states?.states ?? []).map((s) => ({ value: s.id, label: s.name }))
              : f.key === "label"
                ? (labels?.labels ?? []).map((l) => ({ value: l.id, label: l.name }))
                : f.key === "phase"
                  ? f.options.map((o) => ({ value: o, label: t(`cards_rules.phase.${o}`) }))
                  : f.options.map((o) => ({ value: o, label: t(`cards_rules.option.${o}`) })),
        operators: f.operators.map((o) => ({ key: o, label: t(`cards_rules.operator.${o}`) })),
      };
      if (field.prefix) field.placeholder = t("cards_rules.field_name");
      return field;
    }),
  };
}

/** The board's states or labels changed (the dialog's panes edit them on the spot): the choices of the actions that name them follow, in place. */
export function setChoices(schema, { states, labels }) {
  const board = { states, labels, marks: schema.marks, lanes: schema.lanes, own: schema.own };
  for (const action of schema.actions) {
    const spec = PARAMS[action.key];
    if (!spec || !["set_state", "labels"].includes(action.key)) continue;
    action.params = spec.params(board);
    action.detail = (params) => spec.detail(params, board);
    action.problem = (params) => spec.problem(params, board);
    action.defaults = typeof spec.defaults === "function" ? spec.defaults(board) : spec.defaults;
  }
}

/** Why a rule cannot be saved yet because of its settings (the text), or null: the state it sets or a label it changes is not there, or an action has no effect, or *Notify* has nothing to tell about. */
export function problemOf(schema, rule) {
  for (const { action, params } of actionsOf(rule)) {
    const found = schema.actions.find((a) => a.key === action)?.problem?.(params ?? {});
    if (found) return found;
  }
  return lackOf(schema, rule);
}
