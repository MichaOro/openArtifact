/* The kinds of provider the dialog and the agent editor know (ADR-184, 5.5): pure helpers, no DOM, so a test can read them
 * (tests/js/provider-kinds.test.mjs). OpenRouter and OpenCode Zen fix their address in the application: the dialog takes no address
 * for them, no models by hand and no further interface. OpenCode Zen is OpenCode's own service and is used by OpenCode only, so it
 * is never the default provider and an internal agent is not offered it. */

export const OPENAI_COMPATIBLE = "openai_compatible";
export const OPENROUTER = "openrouter";
export const OPENCODE_ZEN = "opencode_zen";

/** The kinds that fix their address, in the order the dialog offers them. */
export const FIXED_KINDS = [OPENROUTER, OPENCODE_ZEN];
/** The kinds that only OpenCode uses (the server refuses them to anyone else: `agents/resolve.py`, `ONLY_FOR`). */
const OPENCODE_ONLY = [OPENCODE_ZEN];

/** The address the dialog shows, read-only, for a kind that has one worth showing: the one of the server (`OPENCODE_ZEN_URL` of `agents/client.py`). */
const SHOWN_ADDRESS = { [OPENCODE_ZEN]: "https://opencode.ai/inference/openai/v1" };
/** The name the dialog suggests for a new provider of a kind. */
const SUGGESTED_NAME = { [OPENROUTER]: "OpenRouter", [OPENCODE_ZEN]: "OpenCode Zen" };

export const isFixed = (kind) => FIXED_KINDS.includes(kind);
export const isOpenCodeOnly = (kind) => OPENCODE_ONLY.includes(kind);
export const shownAddress = (kind) => SHOWN_ADDRESS[kind] ?? "";

/**
 * The name a field holds after the kind changed: a name the user typed stays; an empty one or one the dialog suggested itself
 * becomes the suggestion of the new kind (the empty text for a kind that has none).
 */
export function nameAfterKindChange(kind, current) {
  const typed = String(current ?? "").trim();
  if (typed && !Object.values(SUGGESTED_NAME).includes(typed)) return current;
  return SUGGESTED_NAME[kind] ?? "";
}

/** The kind a new provider starts with: OpenRouter while there is none (as it always was), else an OpenAI-compatible endpoint. OpenCode Zen is never the first choice. */
export function firstKind(providers) {
  return (providers ?? []).some((provider) => provider.kind === OPENROUTER) ? OPENAI_COMPATIBLE : OPENROUTER;
}

/** Which kinds of the select can be chosen for a new provider: a fixed kind only while there is none of it. */
export const isOffered = (kind, providers) => !isFixed(kind) || !(providers ?? []).some((provider) => provider.kind === kind);

/** The providers an internal agent can choose from: without those of a kind that is for OpenCode only, unless one of them is the choice already (a configuration is never hidden). */
export function choosableByInternal(providers, selected = null) {
  return (providers ?? []).filter((provider) => !isOpenCodeOnly(provider.kind) || provider.id === selected);
}
