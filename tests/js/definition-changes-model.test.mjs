/* The pure parts of the Changes tab of pipelines, actions, guards and agents (static/js/changes/changes-model.js, ADR-126): the sentence of an
 * entry of the change log, who is named, the marker, and how a fresh first page joins the entries shown. The entries have the shape of
 * GET /api/{pipelines|actions|guards|agents}/{id}/changes. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { actorName, concerns, isAssistant, listNames, markerOf, namesOf, routeOf, sentenceOf, withFresh } from "../../openartifact/static/js/changes/changes-model.js";

let n = 0;
const entry = (kind, data = {}, extra = {}) => ({
  id: `c-${++n}`,
  object_type: "pipeline",
  object_id: "p-1",
  kind,
  actor_kind: "user",
  actor_name: "user",
  data,
  created_at: "2026-12-01T08:00:00Z",
  ...extra,
});

test("a known kind says what happened and names the nodes, fields or connections involved", () => {
  assert.equal(sentenceOf(entry("created")), "created it");
  assert.equal(sentenceOf(entry("draft", { fields: ["system_prompt", "model"] })), "changed the draft: system_prompt, model");
  assert.equal(sentenceOf(entry("draft")), "changed the draft");
  assert.equal(sentenceOf(entry("node_added", { nodes: ["Review"] })), "added Review");
  assert.equal(sentenceOf(entry("node_removed", { node: "Review" })), "removed Review");
  assert.equal(sentenceOf(entry("edge_added", { edge: "A to B" })), "connected A to B");
  assert.equal(sentenceOf(entry("edge_removed")), "removed a connection");
  assert.equal(sentenceOf(entry("published", { number: 3 })), "published version 3");
  assert.equal(sentenceOf(entry("renamed", { from: "Old", to: "New" })), "renamed it from Old to New");
  assert.equal(sentenceOf(entry("renamed", { to: "New" })), "renamed it to New");
});

test("a kind that is not known reads as the kind and the names in its data, never as an empty line", () => {
  assert.equal(sentenceOf(entry("tags_set", { tags: ["a", "b"], count: 2 })), "tags set: a, b");
  assert.equal(sentenceOf(entry("tags_set", { "": null })), "tags set");
  assert.equal(sentenceOf(entry("x-y")), "x y");
  assert.equal(sentenceOf({ kind: "odd" }), "odd", "an entry without data at all");
});

test("a hidden value (***) and an empty text are not names, and a long list is cut", () => {
  assert.deepEqual(namesOf({ token: "***", fields: ["a", "", "a", "b"] }), ["a", "b"]);
  assert.equal(listNames(["1", "2", "3", "4", "5", "6"]), "1, 2, 3, 4, 5, …");
  assert.equal(sentenceOf(entry("draft", { fields: ["1", "2", "3", "4", "5", "6"] })), "changed the draft: 1, 2, 3, 4, 5, …");
});

test("the assistant is named and marked on its own, every other actor reads as in the card's history", () => {
  const assistant = entry("node_added", { nodes: ["Review"] }, { actor_kind: "assistant", actor_name: "assistant" });
  assert.equal(actorName(assistant), "Assistant");
  assert.equal(isAssistant(assistant), true);
  assert.deepEqual(markerOf(assistant), { icon: "agent", tone: "accent" });
  assert.equal(isAssistant(entry("created")), false);
  assert.equal(actorName(entry("created", {}, { actor_kind: "user", actor_name: "You" })), "You");
  assert.equal(actorName(entry("created", {}, { actor_kind: "api", actor_name: "build-token" })), "build-token");
  assert.equal(actorName(entry("created", {}, { actor_kind: "system", actor_name: "unknown" })), "someone");
});

test("the marker of a known kind has its icon, an unknown kind the muted gear", () => {
  assert.deepEqual(markerOf(entry("node_removed")), { icon: "trash", tone: "bad" });
  assert.deepEqual(markerOf(entry("published")), { icon: "check", tone: "ok" });
  assert.deepEqual(markerOf(entry("something_new")), { icon: "settings", tone: "muted" });
});

test("the route pages by the cursor of the previous page and the event is matched by type and id", () => {
  assert.equal(routeOf("pipeline", "p 1"), "/api/pipelines/p%201/changes?limit=50");
  assert.equal(routeOf("agent", "a-1", { before: "abc", limit: 20 }), "/api/agents/a-1/changes?limit=20&before=abc");
  assert.equal(concerns({ object_type: "guard", object_id: "g-1" }, "guard", "g-1"), true);
  assert.equal(concerns({ object_type: "guard", object_id: "g-1" }, "agent", "g-1"), false);
  assert.equal(concerns({ object_type: "guard", object_id: "g-2" }, "guard", "g-1"), false);
  assert.equal(concerns(undefined, "guard", "g-1"), false);
});

test("a fresh first page joins the entries shown: new ones on top, older pages stay, nothing twice", () => {
  const a = entry("created", {}, { created_at: "2026-12-01T08:00:00Z" });
  const b = entry("draft", {}, { created_at: "2026-12-01T09:00:00Z" });
  const c = entry("draft", {}, { created_at: "2026-12-01T10:00:00Z" });
  const shown = [b, a];
  assert.deepEqual(withFresh(shown, [c, b]).map((e) => e.id), [c.id, b.id, a.id]);
  assert.deepEqual(withFresh([], [b, a]).map((e) => e.id), [b.id, a.id]);
  assert.deepEqual(withFresh(shown, [b]).map((e) => e.id), [b.id, a.id]);
});
