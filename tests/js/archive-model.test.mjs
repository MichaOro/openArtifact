/* The pure parts of the archive view (static/js/tasks/archive-model.js): the orders, the search text, the rows of the Context tab. */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  ARCHIVE_SORTS,
  LANE_GONE,
  NO_PIPELINE,
  SORTS,
  archiveAddress,
  archiveFilters,
  archiveInAddress,
  archiveMatches,
  archiveQuery,
  archiveRank,
  contextRows,
  fieldText,
  laneOptions,
  labelOptions,
  pipelineOptions,
  searchText,
  stageOptions,
  stateOptions,
} from "../../openartifact/static/js/tasks/archive-model.js";
import * as filterModel from "../../openartifact/static/js/components/list-filter-model.js";
import { sentenceOf } from "../../openartifact/static/js/tasks/activity-model.js";

const card = (number, title, archivedAt) => ({ number, title, archived_at: archivedAt });
const order = (key, cards) => [...cards].sort(SORTS.find((s) => s.key === key).compare).map((c) => c.title);
const CARDS = [card(1, "Beta", "2026-01-02T00:00:00Z"), card(2, "alpha", "2026-01-03T00:00:00Z"), card(3, "Gamma", "2026-01-01T00:00:00Z")];

test("the archive is ordered by the time of entry, newest first, and can be turned around or sorted by title", () => {
  assert.deepEqual(SORTS.map((s) => s.key), ["archived", "archived_asc", "title", "title_desc"]);
  assert.deepEqual(order("archived", CARDS), ["alpha", "Beta", "Gamma"]);
  assert.deepEqual(order("archived_asc", CARDS), ["Gamma", "Beta", "alpha"]);
  assert.deepEqual(order("title", CARDS), ["alpha", "Beta", "Gamma"]);
  assert.deepEqual(order("title_desc", CARDS), ["Gamma", "Beta", "alpha"]);
});

test("cards that came in at the same time keep their number order", () => {
  const same = [card(5, "b", "2026-01-01T00:00:00Z"), card(4, "a", "2026-01-01T00:00:00Z")];
  assert.deepEqual(order("archived", same).map((x) => x), ["a", "b"]);
});

test("the search reads number, title and the first words of the text", () => {
  assert.equal(searchText({ number: 7, title: "Moon", preview: "first words", body: "ignored" }), "#7 Moon first words");
  assert.equal(searchText({ number: 7, title: "Moon", body: "body text" }), "#7 Moon body text");
});

test("a field value is said in words; nothing is null", () => {
  assert.equal(fieldText(""), null);
  assert.equal(fieldText(null), null);
  assert.equal(fieldText(3), "3");
  assert.equal(fieldText(true), "Yes");
  assert.equal(fieldText(false), "No");
});

test("the context is the lane it came from, the parent and the fields that are set; never pipeline, stage or action", () => {
  const task = { archived_from_lane: "Backlog", parent_id: "p1", fields: { secret: "bye", empty: "", other: 2 }, pipeline_id: "x", stage_id: "y", action_id: "z" };
  const rows = contextRows(task, [{ name: "secret", label: "Secret" }], "Mother");
  assert.deepEqual(rows, [
    { label: "From lane", value: "Backlog" },
    { label: "Parent", value: "Mother" },
    { label: "Secret", value: "bye" },
    { label: "other", value: "2" },
  ]);
});

test("a lane that is gone and a parent that is not on the board are said so", () => {
  const rows = contextRows({ archived_from_lane: null, parent_id: "p1", fields: {} }, [], null);
  assert.deepEqual(rows.map((r) => r.value), ["(lane no longer exists)", "(not on the board)"]);
  assert.equal(contextRows({ archived_from_lane: "A", parent_id: null, fields: {} }, [], null).length, 1);
});

test("the history says archived and unarchived", () => {
  assert.equal(sentenceOf({ kind: "archived", data: {} }), "moved it to the archive");
  assert.equal(sentenceOf({ kind: "unarchived", data: { to: "MVP" } }), "took it out of the archive, back to MVP");
  assert.equal(sentenceOf({ kind: "unarchived", data: {} }), "took it out of the archive");
});

const REFERRING = { number: 262, title: "Follow up", body: "see #272 for details" };
const TARGET = { number: 272, title: "Target card", body: "" };

test("a query of the form #123 finds the card with that number and not a card that only mentions it", () => {
  assert.equal(archiveMatches(TARGET, "#272"), true);
  assert.equal(archiveMatches(REFERRING, "#272"), false);
  assert.equal(archiveMatches(TARGET, " #272 "), true);
  assert.equal(archiveMatches({ number: 2720, title: "x", body: "" }, "#272"), false);
});

test("plain digits find the card with that number and cards with the digits in the title, never in the text; the card with the number comes first", () => {
  assert.equal(archiveMatches(REFERRING, "272"), false);
  assert.equal(archiveMatches({ number: 5, title: "Fix 272 errors", body: "" }, "272"), true);
  assert.equal(archiveMatches(TARGET, "272"), true);
  assert.ok(archiveRank(TARGET, "272") < archiveRank(REFERRING, "272"));
  assert.equal(archiveRank(REFERRING, "#272"), archiveRank(REFERRING, "text"));
});

test("a text query is unchanged: case is ignored and the body is read", () => {
  assert.equal(archiveMatches(REFERRING, "FOLLOW"), true);
  assert.equal(archiveMatches(REFERRING, "details"), true);
  assert.equal(archiveMatches(TARGET, "details"), false);
});

// ── the archive on the server (card #586, ADR-180) ──

test("the filters of the archive: the lane and the period first (two clicks each), then status, labels, parent, questions, pipeline and stage", () => {
  const filters = archiveFilters(async () => []);
  assert.deepEqual(filters.map((f) => [f.key, f.kind]), [
    ["from_lane", "choice"],
    ["period", "period"],
    ["state", "choice"],
    ["label", "multi"],
    ["relation", "choice"],
    ["open_questions", "choice"],
    ["pipeline", "select"],
    ["stage", "select"],
  ]);
  const period = filters[1];
  assert.deepEqual(period.presets, { "1d": 86400, "7d": 604800, "30d": 2592000 });
  assert.deepEqual([period.since, period.until], ["archived_since", "archived_until"]);
  assert.deepEqual(filters[7].dependsOn, { key: "pipeline", except: [NO_PIPELINE] });
  assert.ok(filters.filter((f) => f.kind === "choice" && f.key !== "relation" && f.key !== "open_questions").every((f) => f.dynamic), "lanes and states come later");
});

test("the query for the server: archived cards only, the order as the server names it, the rest as the bar and the pager gave it", () => {
  const query = new URLSearchParams("q=crash&from_lane=L1&label=Bug&label=Urgent&sort=created_asc&limit=24&offset=48");
  assert.equal(archiveQuery(query).toString(), "archived=only&sort=created_at&order=asc&q=crash&from_lane=L1&label=Bug&label=Urgent&limit=24&offset=48");
  assert.equal(archiveQuery(new URLSearchParams("sort=number")).toString(), "archived=only&sort=number&order=desc");
  assert.equal(archiveQuery(new URLSearchParams("sort=what")).toString(), "archived=only&sort=archived_at&order=desc", "an unknown order: the default");
  assert.deepEqual(ARCHIVE_SORTS.map((s) => s.value), ["archived", "archived_asc", "title", "title_desc", "created", "created_asc", "number", "number_asc"]);
});

test("a bar with the archive's filters sends what the server takes, and a period as two moments", () => {
  const filters = archiveFilters(async () => []);
  const config = { prefix: "archive.", filters, sorts: ARCHIVE_SORTS.map((s) => s.value), defaultSort: "archived" };
  const state = filterModel.fromSearch(config, "?view=archive&archive.from_lane=L1&archive.period=7d&archive.relation=no_parent&archive.pipeline=none&archive.stage=S1&archive.open_questions=true");
  const now = Date.parse("2026-12-12T00:00:00Z");
  assert.equal(
    archiveQuery(filterModel.toQuery(config, state, now)).toString(),
    "archived=only&sort=archived_at&order=desc&from_lane=L1&archived_since=2026-12-05T00%3A00%3A00.000Z&relation=no_parent&open_questions=true&pipeline=none",
    "no stage of 'no pipeline'",
  );
});

test("the options of the filters: lanes by id with 'Lane deleted', states by id, labels by name, 'No pipeline' first, stages only", () => {
  assert.deepEqual(laneOptions([{ id: "L1", title: "Done" }]).map((o) => o.value), ["L1", LANE_GONE]);
  assert.deepEqual(stateOptions([{ id: "S1", name: "Open" }]), [{ value: "S1", label: "Open" }]);
  assert.deepEqual(labelOptions([{ id: "X", name: "Bug" }]), [{ value: "Bug", label: "Bug" }]);
  assert.deepEqual(pipelineOptions([{ id: "P1", name: "Flow" }]).map((o) => o.value), [NO_PIPELINE, "P1"]);
  assert.deepEqual(stageOptions([{ id: "A", kind: "stage", name: "Build" }, { id: "B", kind: "pipeline", name: "Other" }]), [{ value: "A", label: "Build" }]);
});

test("the board page's address shows the archive with view=archive; hiding it takes its names away and keeps the others", () => {
  assert.ok(archiveInAddress("?view=archive&archive.q=x"));
  assert.ok(!archiveInAddress("?q=x"));
  assert.equal(archiveAddress("?q=board", true), "?q=board&view=archive");
  assert.equal(archiveAddress("?q=board&view=archive&archive.q=x&archive.label=Bug", false), "?q=board");
  assert.equal(archiveAddress("?view=archive", false), "");
});
