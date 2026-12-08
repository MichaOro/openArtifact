import test from "node:test";
import assert from "node:assert/strict";
import { filterPlaces, placesOf } from "../../openartifact/static/js/editor/mapping-targets-model.js";

// Where a mapping can go in a node (editor/mapping-targets-model.js): a place is a setting whose text takes references, decided by the type of the setting and its `references`
// flag, never by the name of a kind. What is made of rows or of parts is said to be mapped in the node window; a prompt, code and every other type are no place.
const setting = (key, extra = {}) => ({ key, label: key.toUpperCase(), type: "text", stored_in: "config", default: "", references: "context", section: "definition", level: "core", max_length: 500, ...extra });
const node = (config = {}) => ({ id: "n1", kind: "any", name: "N", config });
const keys = (found) => found.places.map((place) => place.key);

test("a text or a lines setting that takes references is a place, in the order of the settings", () => {
  const found = placesOf(node(), [setting("url", { references: "all" }), setting("body", { type: "lines", max_length: 100000 }), setting("name", { references: null })]);
  assert.deepEqual(keys(found), ["url", "body"]);
  assert.equal(found.reason, null);
  assert.deepEqual(found.places.map((place) => [place.multiline, place.maxLength]), [[false, 500], [true, 100000]]);
});

test("a place says whether it is empty or has text, from what the node stores or else the default of the setting", () => {
  const settings = [setting("a"), setting("b", { default: "from the default" }), setting("c")];
  const found = placesOf(node({ a: "  ", c: "text" }), settings);
  assert.deepEqual(found.places.map((place) => [place.key, place.state, place.text]), [["a", "empty", "  "], ["b", "text", "from the default"], ["c", "text", "text"]]);
});

test("a prompt of an agent is no place; a node with prompts only says so", () => {
  const found = placesOf(node(), [setting("system_prompt", { type: "lines", references: "prompt" })]);
  assert.deepEqual([found.places, found.reason], [[], "prompt"]);
});

test("code is no place, whatever its flag, and a node whose only text is code says so", () => {
  const found = placesOf(node(), [setting("json", { type: "code", references: "context" })]);
  assert.deepEqual([found.places, found.reason], [[], "code"]);
  assert.equal(placesOf(node(), [setting("code", { type: "code", references: null })]).reason, "none"); // code that takes no references is nothing to talk about
});

test("every other type takes no reference", () => {
  const types = ["select", "integer", "number", "size", "switch", "credential", "retry", "sources"];
  const found = placesOf(node(), types.map((type) => setting(`s_${type}`, { type })));
  assert.deepEqual([found.places, found.elsewhere, found.reason], [[], [], "none"]);
});

test("conditions, changes, the values of an Output and the name = value rows are mapped in the node window: they are listed apart", () => {
  const settings = [
    setting("conditions", { type: "conditions", references: null }),
    setting("changes", { type: "changes" }),
    setting("outputs", { type: "fields", field_extra: "value", references: null }),
    setting("inputs", { type: "lines" }),
    setting("fields", { type: "lines" }),
    setting("input_files", { type: "lines" }),
    setting("answer_format", { type: "fields", references: null }), // fields with no value: nothing takes a reference
  ];
  const found = placesOf(node(), settings);
  assert.deepEqual(found.places, []);
  assert.deepEqual(found.elsewhere.map((s) => s.key), ["conditions", "changes", "outputs", "inputs", "fields", "input_files"]);
  assert.equal(found.reason, "window");
});

test("a node with places and settings in the window has both: the places are usable and the rest is listed", () => {
  const found = placesOf(node(), [setting("inputs", { type: "lines" }), setting("repo")]);
  assert.deepEqual(keys(found), ["repo"]);
  assert.deepEqual(found.elsewhere.map((s) => s.key), ["inputs"]);
  assert.equal(found.reason, null);
});

test("a setting that is not shown for the node is not a place (the value of another setting decides)", () => {
  const settings = [setting("mode", { type: "select", references: null, default: "a" }), setting("one", { shown_when: { setting: "mode", values: ["a"] } }), setting("two", { shown_when: { setting: "mode", values: ["b"] } })];
  assert.deepEqual(keys(placesOf(node(), settings)), ["one"]);
  assert.deepEqual(keys(placesOf(node({ mode: "b" }), settings)), ["two"]);
});

test("a setting that is stored outside the config is no place", () => {
  assert.deepEqual(placesOf(node(), [setting("name", { stored_in: "column" })]).reason, "none");
});

test("a setting that takes its text from another definition and has none of its own cannot take a reference: appending to what shows would overwrite it", () => {
  const settings = [setting("repo", { inherits: "agent" })];
  const found = placesOf(node(), settings);
  assert.deepEqual([keys(found), found.places[0].disabled, found.reason], [["repo"], "inherited", "inherited"]);
  const own = placesOf(node({ repo: "owner/name" }), settings);
  assert.deepEqual([own.places[0].disabled, own.reason], [null, null]);
});

test("a stored value that is no text is shown as not readable and takes nothing", () => {
  const found = placesOf(node({ url: { not: "text" } }), [setting("url")]);
  assert.deepEqual([found.places[0].disabled, found.places[0].text, found.reason], ["not_text", "", "inherited"]);
});

test("the search finds a place by its label, its key or its help, every word", () => {
  const places = placesOf(node(), [setting("url", { label: "URL", help: "The address to call" }), setting("body", { label: "Body", help: "What is sent" })]).places;
  assert.deepEqual(filterPlaces(places, "address").map((p) => p.key), ["url"]);
  assert.deepEqual(filterPlaces(places, "BODY sent").map((p) => p.key), ["body"]);
  assert.deepEqual(filterPlaces(places, "body address"), []);
  assert.equal(filterPlaces(places, "  ").length, 2);
});

// The same rules on the descriptions the server gives of the real kinds (tests/fixtures/node-types.json): what a user can map into, kind by kind.
const { readFileSync } = await import("node:fs");
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const real = (kind, config = {}) => placesOf({ id: "x", kind, name: kind, config }, DESCRIBED.get(kind).settings);

test("the places of the real kinds follow from the type and the flag of their settings", () => {
  assert.deepEqual(keys(real("http")), ["url", "headers", "body"]);
  assert.deepEqual(keys(real("switch")), ["value", "case_1", "case_2", "case_3", "case_4", "case_5", "case_6"]);
  assert.deepEqual(keys(real("for_each")).slice(0, 2), ["list", "collect"]);
  assert.deepEqual(keys(real("sqlite")), ["values"]); // the query is code
  assert.deepEqual(keys(real("workbench", { operation: "Add" })), ["file_name", "source"]);
  assert.deepEqual(keys(real("workbench")), []); // List takes no file name: what is not shown is no place
  assert.deepEqual(keys(real("artifact", { operation: "Add comment" })), ["text"]);
  assert.deepEqual(keys(real("github", { operation: "Create comment" })), ["repository", "number", "comment"]);
});

test("an Edit Fields node maps into its Markdown text and says its rows are mapped in the node window; the JSON text is code and no place", () => {
  const found = real("set", { mode: "markdown" });
  assert.deepEqual(keys(found), ["markdown"]);
  const rows = real("set", { mode: "mapping" });
  assert.deepEqual([keys(rows), rows.elsewhere.map((s) => s.key), rows.reason], [[], ["fields"], "window"]);
  const json = real("set", { mode: "json" });
  assert.deepEqual([keys(json), json.reason], [[], "code"]);
});

test("an Agent has no plain place of its own while it takes its repository from the agent: its inputs are mapped in the node window", () => {
  const found = real("agent");
  assert.deepEqual(found.places.map((p) => [p.key, p.disabled]), [["repo", "inherited"], ["base", "inherited"]]);
  assert.deepEqual(found.elsewhere.map((s) => s.key), ["inputs"]);
  assert.equal(found.reason, "inherited");
  assert.equal(real("agent", { repo: "o/r" }).reason, null);
});

test("a kind that takes no reference says why: If and Output are mapped in the node window, the others take none, Execute Command only has code", () => {
  assert.deepEqual([real("if").reason, real("output").reason], ["window", "window"]);
  for (const kind of ["trigger", "timer", "stage", "context", "http_tool"]) assert.deepEqual([kind, real(kind).places.length, real(kind).reason === null], [kind, 0, false]);
  assert.equal(real("code").reason, "none"); // its code is stored as it is, no ${...}
});

test("no place of a real kind has a limit missing and every place is a text or lines setting that takes references", () => {
  for (const [kind, described] of DESCRIBED) {
    const byKey = new Map(described.settings.map((s) => [s.key, s]));
    for (const place of real(kind).places) {
      const own = byKey.get(place.key);
      assert.ok(["text", "lines"].includes(own.type) && ["context", "all"].includes(own.references), `${kind}.${place.key}`);
      assert.ok(Number.isInteger(place.maxLength) && place.maxLength > 0, `${kind}.${place.key} has a limit`);
    }
  }
});
