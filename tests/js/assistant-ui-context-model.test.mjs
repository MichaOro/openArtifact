/* What the page tells the assistant about the screen (assistant/ui-context-model.js, card #289): a fixed shape, no credential fields, cut to the wire bounds. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const { WIRE, TEXT_KINDS, buildReport, isSecretName, pathOf, settingTexts, textItem, textKindOf } = await import(`${JS}assistant/ui-context-model.js`);

const code = { key: "script", label: "Script", type: "code", stored_in: "config" };
const note = { key: "note", label: "Note", type: "lines", stored_in: "config" };

test("a node gives its text settings with the kind of text each is", () => {
  const node = { id: "n1", config: { script: "print(1)", note: "words", user_prompt: "ask", system_prompt: "be calm" } };
  const settings = [
    code,
    note,
    { key: "user_prompt", label: "User prompt", type: "lines", stored_in: "config" },
    { key: "system_prompt", label: "System prompt", type: "lines", stored_in: "config" },
  ];
  assert.deepEqual(
    settingTexts(node, settings).map((t) => [t.kind, t.label, t.text]),
    [
      ["code", "Script", "print(1)"],
      ["config_text", "Note", "words"],
      ["agent_user_prompt", "User prompt", "ask"],
      ["agent_system_prompt", "System prompt", "be calm"],
    ],
  );
});

test("a credential setting and a field named like one are never read", () => {
  const node = { id: "n1", config: { token: "ghp_secret", api_key: "k", header: "Authorization: x", visible: "ok", cred: "name" } };
  const settings = [
    { key: "token", label: "Token", type: "text", stored_in: "config" },
    { key: "api_key", label: "Key", type: "text", stored_in: "config" },
    { key: "header", label: "Authorization header", type: "text", stored_in: "config" },
    { key: "cred", label: "Account", type: "credential", stored_in: "config" },
    { key: "visible", label: "Visible", type: "text", stored_in: "config" },
  ];
  const found = settingTexts(node, settings);
  assert.deepEqual(found.map((t) => t.text), ["ok"]);
  assert.ok(!JSON.stringify(found).includes("ghp_secret"));
});

test("a number, a switch, an empty text and a text of the wrong type are not texts", () => {
  const node = { id: "n1", config: { a: 3, b: true, c: "  ", d: { x: 1 } } };
  const settings = ["a", "b", "c", "d"].map((key) => ({ key, label: key, type: "text", stored_in: "config" }));
  assert.deepEqual(settingTexts(node, settings), []);
});

test("the words that name a credential are the ones the server leaves out too", () => {
  for (const name of ["Password", "API key", "api_key", "Auth token", "Secret names", "Cookie", "Bearer", "private_key", "key"]) assert.ok(isSecretName(name), name);
  for (const name of ["Prompt", "Script", "Body", "Monkey", "Keyboard shortcut"]) assert.ok(!isSecretName(name), name);
  const server = readFileSync(new URL("../../openartifact/assistant/ui_context.py", import.meta.url), "utf8");
  assert.match(server, /secret\|passw\|token\|credential\|auth\|cookie\|bearer\|cert\|private\|apikey/);
});

test("the report has the fixed shape: a listed kind, a path without a query, the first subject and node, the wire bounds", () => {
  const long = "x".repeat(WIRE.text + 50);
  const report = buildReport(
    { pathname: "/pipelines/flow?token=abc#top", title: "Flow" },
    [
      { subject: { kind: "pipeline", id: "p1", name: "Flow" }, node: { id: "n1", kind: "code", name: "Prepare" }, texts: [{ kind: "code", label: "Script", text: long }] },
      { subject: { kind: "card", number: 4 }, node: { id: "n2", kind: "x" }, texts: [{ kind: "window", label: "Other", text: "dropped" }] },
    ],
  );
  assert.equal(report.path, "/pipelines/flow");
  assert.deepEqual(report.subject, { kind: "pipeline", id: "p1", name: "Flow" });
  assert.deepEqual(report.node, { id: "n1", kind: "code", name: "Prepare" });
  assert.equal(report.texts.length, 1);
  assert.equal(report.texts[0].text.length, WIRE.text);
  assert.deepEqual(Object.keys(report).sort(), ["node", "path", "subject", "texts", "title"]);
});

test("at most the bounded number of texts, and an unknown subject kind is dropped", () => {
  const texts = Array.from({ length: WIRE.texts + 5 }, (_, n) => ({ kind: "config_text", label: `L${n}`, text: "t" }));
  const report = buildReport({ pathname: "/", title: "" }, [{ subject: { kind: "window", name: "another" }, texts }]);
  assert.equal(report.texts.length, WIRE.texts);
  assert.ok(!("subject" in report) && !("node" in report));
});

test("a page that says nothing gives a report with the path only", () => {
  assert.deepEqual(buildReport({ pathname: "/settings/personal", title: "Personal" }, []), { path: "/settings/personal", title: "Personal", texts: [] });
  assert.equal(pathOf("https://evil.example/x"), "/");
  assert.equal(textItem("password", "x", "y"), null);
  assert.equal(textItem("code", "Password", "y"), null);
  assert.ok(TEXT_KINDS.includes(textKindOf(code)));
});

test("the page answers only on request: the reader module listens for the request and reads no other window", () => {
  const source = readFileSync(new URL(`${JS}assistant/ui-context.js`, import.meta.url), "utf8");
  assert.match(source, /type === "assistant\.context_request"/);
  // the request is compared with the tab's OWN stored conversation, at once (`??` waits only when none is stored yet, never for a stranger's id)
  assert.match(source, /sessionId !== \(readSession\(window\.sessionStorage\) \?\? \(await storedSession\(\)\)\)/);
  assert.match(source, /visibilityState !== "visible"/);
  assert.doesNotMatch(source, /setInterval|setTimeout|postMessage|window\.open|\.contentWindow|\.parent\b/);
});
