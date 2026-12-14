/* The kinds of provider the dialog and the agent editor know (static/js/agents/provider-kinds.js, ADR-184, 5.5): which kinds fix their address,
 * the address shown read-only, the name suggested for a new provider, the first kind of a new one, and the providers an internal agent is offered. */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  FIXED_KINDS,
  choosableByInternal,
  firstKind,
  isFixed,
  isOffered,
  isOpenCodeOnly,
  nameAfterKindChange,
  shownAddress,
} from "../../openartifact/static/js/agents/provider-kinds.js";

test("OpenRouter and OpenCode Zen fix their address and an OpenAI-compatible endpoint does not", () => {
  assert.deepEqual(FIXED_KINDS, ["openrouter", "opencode_zen"]);
  assert.equal(isFixed("openrouter"), true);
  assert.equal(isFixed("opencode_zen"), true);
  assert.equal(isFixed("openai_compatible"), false);
  assert.equal(isFixed(undefined), false);
});

test("only OpenCode Zen is for OpenCode only", () => {
  assert.equal(isOpenCodeOnly("opencode_zen"), true);
  assert.equal(isOpenCodeOnly("openrouter"), false);
  assert.equal(isOpenCodeOnly("openai_compatible"), false);
});

test("the dialog shows the address of OpenCode's service, read-only, and no address for the other kinds", () => {
  assert.equal(shownAddress("opencode_zen"), "https://opencode.ai/inference/openai/v1");
  assert.equal(shownAddress("openrouter"), "", "OpenRouter's dialog shows no address field, as before");
  assert.equal(shownAddress("openai_compatible"), "", "the address of an endpoint is typed");
});

test("a new provider is named for a fixed kind; a name the user typed stays, one the dialog suggested follows the kind", () => {
  assert.equal(nameAfterKindChange("opencode_zen", ""), "OpenCode Zen");
  assert.equal(nameAfterKindChange("openrouter", "   "), "OpenRouter");
  assert.equal(nameAfterKindChange("opencode_zen", "OpenRouter"), "OpenCode Zen");
  assert.equal(nameAfterKindChange("openrouter", "OpenCode Zen"), "OpenRouter");
  assert.equal(nameAfterKindChange("openai_compatible", "OpenCode Zen"), "", "an endpoint is not named for a service");
  assert.equal(nameAfterKindChange("openai_compatible", "OpenRouter"), "");
  assert.equal(nameAfterKindChange("opencode_zen", "My gateway"), "My gateway");
  assert.equal(nameAfterKindChange("openai_compatible", "My gateway"), "My gateway");
});

test("a new provider starts as OpenRouter while there is none and never as OpenCode Zen", () => {
  assert.equal(firstKind([]), "openrouter");
  assert.equal(firstKind(undefined), "openrouter");
  assert.equal(firstKind([{ kind: "openai_compatible" }]), "openrouter");
  assert.equal(firstKind([{ kind: "openrouter" }]), "openai_compatible");
  assert.equal(firstKind([{ kind: "opencode_zen" }]), "openrouter");
});

test("a fixed kind is offered for a new provider only while there is none of it", () => {
  const set = [{ kind: "openrouter" }, { kind: "openai_compatible" }];
  assert.equal(isOffered("openrouter", set), false);
  assert.equal(isOffered("opencode_zen", set), true);
  assert.equal(isOffered("opencode_zen", [...set, { kind: "opencode_zen" }]), false);
  assert.equal(isOffered("openai_compatible", set), true, "any number of endpoints");
});

test("an internal agent is not offered a provider that is for OpenCode only, unless it is the choice already", () => {
  const providers = [
    { id: "a", kind: "openrouter" },
    { id: "z", kind: "opencode_zen" },
    { id: "c", kind: "openai_compatible" },
  ];
  assert.deepEqual(
    choosableByInternal(providers).map((p) => p.id),
    ["a", "c"],
  );
  assert.deepEqual(
    choosableByInternal(providers, "z").map((p) => p.id),
    ["a", "z", "c"],
    "a configuration that holds it is not hidden: the server says why it cannot be used",
  );
  assert.deepEqual(choosableByInternal(undefined), []);
});
