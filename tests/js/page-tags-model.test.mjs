/* The tags of the management pages without the page (ADR-176 addendum 1): the names as the server keeps them, the choice of a window that
 * follows a rename and a deletion, the first tag and the "+N" of a row, and what the management may do with a row. */
import assert from "node:assert/strict";
import { test } from "node:test";

const model = await import("../../openartifact/static/js/components/page-tags-model.js");

const GITHUB = { id: "t-gh", name: "GitHub", used_by: 3, created_at: "2026-12-01T00:00:00Z" };
const JIRA = { id: "t-jira", name: "Jira", used_by: 0, created_at: "2026-12-02T00:00:00Z" };
const STRASSE = { id: "t-str", name: "Straße", used_by: 1, created_at: "2026-12-03T00:00:00Z" };
const POOL = { page: "agents", tags: [GITHUB, JIRA, STRASSE], max_tags: 500 };

test("a name is trimmed and its inner white space made one space, as the server keeps it", () => {
  assert.equal(model.tidyName("  Agentic \t  Coding \n"), "Agentic Coding");
  assert.equal(model.tidyName(null), "");
});

test("two names are one tag ignoring case, also beyond ASCII (ß and ss, as the server's casefold)", () => {
  assert.ok(model.sameTag("github", "GitHub"));
  assert.ok(model.sameTag("STRASSE", "Straße"), "ß folds to ss");
  assert.ok(!model.sameTag("Git", "GitHub"));
  assert.ok(model.hasTag(["GitHub", "Jira"], " jira "));
  assert.ok(!model.hasTag(undefined, "Jira"));
});

test("toggling a name removes it in any case or adds it at the end, so the first stays first", () => {
  assert.deepEqual(model.toggled(["GitHub", "Jira"], "github"), ["Jira"]);
  assert.deepEqual(model.toggled(["GitHub"], " Jira "), ["GitHub", "Jira"]);
});

test("the search of the choice keeps the pool's order and finds a part of a name ignoring case", () => {
  assert.deepEqual(model.matching(POOL.tags, "i").map((t) => t.name), ["GitHub", "Jira"]);
  assert.deepEqual(model.matching(POOL.tags, "  ").map((t) => t.name), ["GitHub", "Jira", "Straße"], "an empty text keeps all");
  assert.deepEqual(model.matching(POOL.tags, "strasse").map((t) => t.name), ["Straße"]);
});

test("the choice follows the pool: a rename takes the new name, a deleted tag leaves it, a name made in the management gets its id", () => {
  const entries = model.chosenEntries(["github", "Budget", "Jira"], POOL);
  assert.deepEqual(entries, [
    { id: "t-gh", name: "GitHub" },
    { id: null, name: "Budget" },
    { id: "t-jira", name: "Jira" },
  ], "the pool's spelling; a name the pool has not got keeps no id");
  const after = { ...POOL, tags: [{ ...GITHUB, name: "GitHub Cloud" }, STRASSE, { id: "t-b", name: "budget", used_by: 0 }] };
  assert.deepEqual(model.followPool(entries, after), [
    { id: "t-gh", name: "GitHub Cloud" },
    { id: "t-b", name: "budget" },
  ], "renamed, made in the meantime, and Jira (deleted) left the choice");
  const unknown = [{ id: null, name: "Nowhere" }];
  assert.deepEqual(model.followPool(unknown, after), unknown, "a name still not in the pool stays, so the server says what is wrong");
});

test("the rows of the choice: every tag of the pool with its count, ticked when chosen; a chosen name the pool lacks comes first", () => {
  assert.deepEqual(model.choiceItems(POOL, ["jira"], ""), [
    { value: "GitHub", label: "GitHub", checked: false, count: 3 },
    { value: "Jira", label: "Jira", checked: true, count: 0 },
    { value: "Straße", label: "Straße", checked: false, count: 1 },
  ]);
  assert.deepEqual(model.choiceItems(POOL, ["Budget"], "bud"), [{ value: "Budget", label: "Budget", checked: true, count: null }]);
  assert.deepEqual(model.choiceItems(null, [], "x"), [], "no pool yet: no rows");
});

test("an element carries at most 20 tags", () => {
  assert.ok(model.canAddMore(Array.from({ length: 19 }, (_, i) => `t${i}`)));
  assert.ok(!model.canAddMore(Array.from({ length: 20 }, (_, i) => `t${i}`)));
});

test("a row shows the first tag and puts the rest behind the collector", () => {
  assert.deepEqual(model.splitTags(["A", "B", "C"]), { first: "A", rest: ["B", "C"] });
  assert.deepEqual(model.splitTags(["A"]), { first: "A", rest: [] });
  assert.deepEqual(model.splitTags([]), { first: null, rest: [] });
  assert.deepEqual(model.splitTags(undefined), { first: null, rest: [] });
});

test("a new or renamed name is refused before the request when it is empty, longer than 32 characters or taken on the page", () => {
  assert.equal(model.nameProblem("   ", POOL), "empty");
  assert.equal(model.nameProblem("x".repeat(33), POOL), "too_long");
  assert.equal(model.nameProblem("x".repeat(32), POOL), null);
  assert.equal(model.nameProblem(" github ", POOL), "taken");
  assert.equal(model.nameProblem("GITHUB", POOL, { except: "t-gh" }), null, "its own name in another case is a rename");
  assert.equal(model.nameProblem("Jira", POOL, { except: "t-gh" }), "taken");
});

test("deleting a tag that elements carry asks first; one nobody carries goes at once", () => {
  assert.equal(model.deleteKind(GITHUB), "confirm");
  assert.equal(model.deleteKind(JIRA), "plain");
});

test("the pages with a pool are the server's four", () => {
  assert.deepEqual([...model.PAGES], ["agents", "guards", "pipelines", "actions"]);
  assert.equal(model.MAX_TAGS, 20);
  assert.equal(model.MAX_TAG_LENGTH, 32);
});

test("a filter follows the pool by id: a renamed tag takes its new name, a deleted one leaves, an unknown name stays", () => {
  const after = { ...POOL, tags: [{ ...GITHUB, name: "GitHub Cloud" }, STRASSE] };
  assert.deepEqual(model.followRenames(["github", "Jira", "Gone"], POOL, after), ["GitHub Cloud", "Gone"]);
  assert.deepEqual(model.followRenames([], POOL, after), []);
});
