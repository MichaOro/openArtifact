/* The thin API clients: which URL and body each call sends. */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

const JS = "../../openartifact/static/js/";
const tasks = await import(`${JS}tasks/api.js`);
const history = await import(`${JS}tasks/history-api.js`);
const { listAllExecutions } = await import(`${JS}executions/api.js`);

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

/** Record [method, url, body] of every call. */
function record() {
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push([options.method ?? "GET", url, options.body === undefined ? undefined : JSON.parse(options.body)]);
    return { status: 200, ok: true, headers: new Headers(), json: async () => ({}) };
  };
  return calls;
}

test("tasks", async () => {
  const calls = record();
  await tasks.listTasks();
  await tasks.createTask({ title: "T", body: "", status: "backlog" });
  await tasks.updateTask("a/b", { title: "New" });
  await tasks.deleteTask("a b");
  await tasks.listRuns();
  await tasks.listStages("p 1");
  assert.deepEqual(calls, [
    ["GET", "/api/tasks", undefined],
    ["POST", "/api/tasks", { title: "T", body: "", status: "backlog" }],
    ["PATCH", "/api/tasks/a%2Fb", { title: "New" }],
    ["DELETE", "/api/tasks/a%20b", undefined],
    ["GET", "/api/runs?view=board", undefined], // the board reads its runs as summary rows (8e5e3e55)
    ["GET", "/api/pipelines/p%201/stages", undefined],
  ]);
});

test("the board asks for the preview of the texts, every other list read keeps the whole text", async () => {
  const calls = record();
  await tasks.listBoardTasks();
  await tasks.listTasks();
  await tasks.listArchive("archived=only&sort=archived_at&order=desc&limit=12&offset=0");
  // the archive asks for one page of what its list bar chose (ADR-180), not a fixed 500 cards
  assert.deepEqual(calls.map((c) => c[1]), [
    "/api/tasks?body=preview",
    "/api/tasks",
    "/api/tasks?archived=only&sort=archived_at&order=desc&limit=12&offset=0",
  ]);
});

test("the archive's page carries the count of every card that fits, from X-Total-Count", async () => {
  globalThis.fetch = async () => ({ status: 200, ok: true, headers: new Headers({ "X-Total-Count": "621" }), json: async () => [{ id: "a" }] });
  assert.deepEqual(await tasks.listArchive("archived=only&limit=1&offset=0"), { items: [{ id: "a" }], total: 621 });
  globalThis.fetch = async () => ({ status: 200, ok: true, headers: new Headers(), json: async () => [{ id: "a" }, { id: "b" }] });
  assert.deepEqual(await tasks.listArchive("archived=only"), { items: [{ id: "a" }, { id: "b" }], total: 2 }, "without the header: the items");
});

test("placeTask sends only what is given; beforeId null means the end of the lane", async () => {
  const calls = record();
  await tasks.placeTask("1", { status: "done", beforeId: "2" });
  await tasks.placeTask("1", { beforeId: null });
  await tasks.placeTask("1", { status: "backlog" });
  await tasks.placeTask("1");
  assert.deepEqual(calls.map((c) => c[2]), [{ status: "done", before_id: "2" }, { before_id: null }, { status: "backlog" }, {}]);
});

test("runs: start sends the start point, stop sends no body", async () => {
  const calls = record();
  await tasks.startRun("t1", { pipeline_id: "p", stage_id: "s", action_id: null });
  await tasks.stopRun("t1");
  assert.deepEqual(calls, [
    ["POST", "/api/tasks/t1/run", { pipeline_id: "p", stage_id: "s", action_id: null }],
    ["POST", "/api/tasks/t1/run/stop", undefined],
  ]);
});

test("history of one artifact", async () => {
  const calls = record();
  await history.listExecutions("t1");
  await history.listExecutions("t1", 5);
  await history.getExecution("t1", "e/1");
  await history.deleteExecution("t1", "e1");
  await history.clearExecutions("t1");
  assert.deepEqual(calls, [
    ["GET", "/api/tasks/t1/executions?limit=100", undefined],
    ["GET", "/api/tasks/t1/executions?limit=5", undefined],
    ["GET", "/api/tasks/t1/executions/e%2F1", undefined],
    ["DELETE", "/api/tasks/t1/executions/e1", undefined],
    ["DELETE", "/api/tasks/t1/executions", undefined],
  ]);
});

test("the global execution list takes the query as built by the filters", async () => {
  const calls = record();
  await listAllExecutions(new URLSearchParams({ status: "failed", limit: "50" }));
  assert.deepEqual(calls, [["GET", "/api/executions?status=failed&limit=50", undefined]]);
});
