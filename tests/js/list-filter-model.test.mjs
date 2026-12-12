/* The filter and the order of a list as a value in the address (ADR-176 addendum 1): definitions are data, the address keeps everything
 * (and leaves the parameters of others alone), the query for the server, the counter, the reset and the click on a tag in a row. */
import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/list-filter-model.js");

const CONFIG = m.managementConfig({ extraSorts: ["used"], defaultSort: "name" });

test("a management list has the tags and the status as filters and the six orders plus its own", () => {
  assert.deepEqual(CONFIG.filters.map((f) => [f.key, f.kind]), [["tag", "multi"], ["status", "choice"]]);
  assert.deepEqual(CONFIG.sorts, ["name", "name_desc", "created", "created_asc", "changed", "changed_asc", "used"]);
  assert.equal(CONFIG.defaultSort, "name");
});

test("the address gives the state: repeated tags, one status, the search and the order; what is not allowed is dropped", () => {
  const state = m.fromSearch(CONFIG, "?tag=GitHub&tag=github&tag=Jira&status=published&status=unpublished&q=%20mail%20&sort=changed");
  assert.deepEqual(state, { q: "mail", values: { tag: ["GitHub", "Jira"], status: ["published"] }, sort: "changed" });
  const odd = m.fromSearch(CONFIG, `?status=draft&sort=status&tag=${"x".repeat(33)}&tag=%20%20`);
  assert.deepEqual(odd, { q: "", values: { tag: [], status: [] }, sort: "name" }, "no order by status (decision 7), the default instead");
  const many = m.fromSearch(CONFIG, `?${Array.from({ length: 25 }, (_, i) => `tag=t${i}`).join("&")}`);
  assert.equal(many.values.tag.length, 20, "at most 20 tags, as the server takes");
});

test("the state goes back to the address; the default order is not written, other parameters stay", () => {
  const state = { q: "mail", values: { tag: ["GitHub", "Jira"], status: ["unpublished"] }, sort: "name" };
  assert.equal(m.toSearch(CONFIG, state), "?q=mail&tag=GitHub&tag=Jira&status=unpublished");
  assert.equal(m.toSearch(CONFIG, { ...state, sort: "used" }, "?view=list&tag=old&sort=changed"), "?view=list&q=mail&tag=GitHub&tag=Jira&status=unpublished&sort=used");
  assert.equal(m.toSearch(CONFIG, m.normalize(CONFIG)), "", "nothing set: the plain address");
  assert.deepEqual(m.fromSearch(CONFIG, m.toSearch(CONFIG, state)), state, "a reload reads what was written");
});

test("the query for the server repeats every tag (AND on the server) and always names the order", () => {
  const state = { q: "", values: { tag: ["GitHub", "Jira"], status: ["published"] }, sort: "name" };
  assert.equal(m.toQuery(CONFIG, state).toString(), "tag=GitHub&tag=Jira&status=published&sort=name");
  assert.equal(m.toQuery(CONFIG, m.normalize(CONFIG)).toString(), "sort=name");
});

test("the counter counts the chosen values, not the search; the list is narrowed by a filter or a search, never by the order", () => {
  const state = { q: "x", values: { tag: ["A", "B"], status: ["published"] }, sort: "changed" };
  assert.equal(m.activeCount(CONFIG, state), 3);
  assert.ok(m.isActive(CONFIG, { q: "x" }));
  assert.ok(!m.isActive(CONFIG, { sort: "changed" }));
});

test("Reset takes the search and the filters away and keeps the order", () => {
  const state = { q: "x", values: { tag: ["A"], status: ["published"] }, sort: "changed" };
  assert.deepEqual(m.cleared(CONFIG, state), { q: "", values: { tag: [], status: [] }, sort: "changed" });
});

test("ticking adds or removes a tag (ignoring case); a status is one or none", () => {
  let state = m.normalize(CONFIG);
  state = m.toggleValue(CONFIG, state, "tag", "GitHub");
  state = m.toggleValue(CONFIG, state, "tag", "Jira");
  assert.deepEqual(state.values.tag, ["GitHub", "Jira"]);
  assert.deepEqual(m.toggleValue(CONFIG, state, "tag", "github").values.tag, ["Jira"]);
  state = m.toggleValue(CONFIG, state, "status", "published");
  assert.deepEqual(m.toggleValue(CONFIG, state, "status", "unpublished").values.status, ["unpublished"], "the other one replaces it");
  assert.deepEqual(m.toggleValue(CONFIG, state, "status", "published").values.status, [], "the same again: All");
  assert.deepEqual(m.toggleValue(CONFIG, state, "nope", "x"), m.normalize(CONFIG, state), "an unknown filter changes nothing");
});

test("a click on a tag in a row filters by exactly that tag; a second click on it takes the filter off", () => {
  const two = { q: "", values: { tag: ["GitHub", "Jira"], status: ["published"] }, sort: "name" };
  const one = m.onlyValue(CONFIG, two, "tag", "Jira");
  assert.deepEqual(one.values, { tag: ["Jira"], status: ["published"] }, "exactly that tag; the status stays");
  assert.deepEqual(m.onlyValue(CONFIG, one, "tag", "jira").values.tag, [], "the same tag again: off");
  assert.ok(m.isChosen(CONFIG, two, "tag", "github"));
  assert.ok(!m.isChosen(CONFIG, two, "tag", "Mail"));
});

test("the definitions are data: another list (an archive) names other filters and the same rules hold", () => {
  const archive = { filters: [{ key: "lane", kind: "multi" }, { key: "kind", kind: "choice", values: ["card", "comment"] }], sorts: ["archived", "title"], defaultSort: "archived" };
  const state = m.fromSearch(archive, "?lane=Done&lane=Done&lane=done&kind=comment&sort=title");
  assert.deepEqual(state.values, { lane: ["Done", "done"], kind: ["comment"] }, "without caseless two cases are two values");
  assert.equal(m.toSearch(archive, state), "?lane=Done&lane=done&kind=comment&sort=title");
  assert.ok(m.sameState(archive, state, m.fromSearch(archive, m.toSearch(archive, state))));
});
