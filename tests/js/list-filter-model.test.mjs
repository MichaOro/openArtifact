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

// ── the kinds of the archive (card #586, ADR-180): a prefix in the address, a select with a dependent one, a period ──

const ARCHIVE = {
  prefix: "archive.",
  filters: [
    { key: "from_lane", kind: "choice" },
    { key: "period", kind: "period", presets: { "1d": 86400, "7d": 604800 }, since: "archived_since", until: "archived_until" },
    { key: "label", kind: "multi", caseless: true },
    { key: "pipeline", kind: "select" },
    { key: "stage", kind: "select", dependsOn: { key: "pipeline", except: ["none"] } },
  ],
  sorts: ["archived", "title"],
  defaultSort: "archived",
};

test("a prefix puts the list's names in the address behind it; the board's own `q` and the API's query keep the plain names", () => {
  const state = m.fromSearch(ARCHIVE, "?q=board&view=archive&archive.q=mail&archive.label=Bug&archive.from_lane=L1&archive.sort=title");
  assert.deepEqual(state, { q: "mail", values: { from_lane: ["L1"], period: [], label: ["Bug"], pipeline: [], stage: [] }, sort: "title" });
  assert.equal(m.toSearch(ARCHIVE, { ...state, q: "post" }, "?q=board&view=archive&archive.q=mail"), "?q=board&view=archive&archive.q=post&archive.from_lane=L1&archive.label=Bug&archive.sort=title");
  assert.equal(m.toQuery(ARCHIVE, state).toString(), "q=mail&from_lane=L1&label=Bug&sort=title");
  assert.equal(m.addressName(ARCHIVE, "sort"), "archive.sort");
});

test("a select holds one value; a filter that depends on another is dropped without it or with one of its exceptions", () => {
  const p = (search) => m.fromSearch(ARCHIVE, search).values;
  assert.deepEqual(p("?archive.pipeline=P1&archive.pipeline=P2&archive.stage=S1").pipeline, ["P1"], "one value");
  assert.deepEqual(p("?archive.pipeline=P1&archive.stage=S1").stage, ["S1"]);
  assert.deepEqual(p("?archive.stage=S1").stage, [], "no stage without its pipeline");
  assert.deepEqual(p("?archive.pipeline=none&archive.stage=S1").stage, [], "no stage of 'no pipeline'");
  assert.ok(!m.dependencyMet(ARCHIVE, { pipeline: ["none"] }, ARCHIVE.filters[4]));
  assert.ok(m.dependencyMet(ARCHIVE, { pipeline: ["P1"] }, ARCHIVE.filters[4]));
});

test("another pipeline takes the stage away; the same pipeline again keeps it", () => {
  const state = m.fromSearch(ARCHIVE, "?archive.pipeline=P1&archive.stage=S1");
  assert.deepEqual(m.withValues(ARCHIVE, state, "pipeline", ["P2"]).values.stage, [], "a stage of P1 is no stage of P2");
  assert.deepEqual(m.withValues(ARCHIVE, state, "pipeline", ["P1"]).values.stage, ["S1"]);
  assert.deepEqual(m.toggleValue(ARCHIVE, state, "pipeline", "P1").values, { ...state.values, pipeline: [], stage: [] }, "All: neither");
});

test("a period is a preset or a range of days; anything else is dropped", () => {
  const value = (v) => m.fromSearch(ARCHIVE, `?archive.period=${encodeURIComponent(v)}`).values.period;
  assert.deepEqual(value("7d"), ["7d"]);
  assert.deepEqual(value("2026-12-01..2026-12-10"), ["2026-12-01..2026-12-10"]);
  assert.deepEqual(value("2026-12-01.."), ["2026-12-01.."], "open at the end");
  assert.deepEqual(value("..2026-12-10"), ["..2026-12-10"], "open at the start");
  for (const bad of ["30d", "..", "2026-12-10..2026-12-01", "2026-13-01..", "yesterday", "2026-12-01"]) assert.deepEqual(value(bad), [], bad);
  assert.deepEqual(m.periodRange("2026-12-01..2026-12-10"), { from: "2026-12-01", to: "2026-12-10" });
  assert.equal(m.rangeValue("2026-12-01", ""), "2026-12-01..");
  assert.equal(m.rangeValue("", ""), "");
  assert.equal(m.activeCount(ARCHIVE, m.fromSearch(ARCHIVE, "?archive.period=7d&archive.label=A&archive.label=B")), 3, "a period counts once");
});

test("the API gets a period as its two moments, worked out when the query is made", () => {
  const now = Date.parse("2026-12-12T12:00:00Z");
  const query = (period) => m.toQuery(ARCHIVE, { values: { period: [period] }, sort: "archived" }, now);
  assert.equal(query("7d").toString(), new URLSearchParams({ archived_since: "2026-12-05T12:00:00.000Z", sort: "archived" }).toString());
  const range = query("2026-12-01..2026-12-10");
  assert.equal(range.get("archived_since"), new Date(2026, 11, 1, 0, 0, 0, 0).toISOString(), "from the start of the first day, here");
  assert.equal(range.get("archived_until"), new Date(2026, 11, 10, 23, 59, 59, 999).toISOString(), "to the end of the last day");
  assert.equal(query("..2026-12-10").get("archived_since"), null);
  assert.equal(query("2026-12-01..").get("archived_until"), null);
  assert.equal(query("7d").get("period"), null, "the name of the filter is not sent");
});
