/* The answer of the assistant is drawn with the shared Markdown renderer (components/markdown.js, card #275): hostile text stays text. The renderer
 * has its own tests (markdown.test.mjs); these are the cases of a model's answer that a tool result or a card can influence. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { FakeNode, installDocument, textOf, uninstallDocument } from "./support.mjs";

const { renderMarkdown } = await import("../../openartifact/static/js/components/markdown.js");

beforeEach(() => installDocument());
afterEach(() => uninstallDocument());

function elements(node, found = []) {
  if (node instanceof FakeNode) {
    if (node.tagName !== "#fragment") found.push(node);
    node.children.forEach((child) => elements(child, found));
  }
  return found;
}
const tags = (text) => elements(renderMarkdown(text)).map((el) => el.tagName);
const links = (text) => elements(renderMarkdown(text)).filter((el) => el.tagName === "a");

test("markup in an answer is text: no script, no image, no handler becomes an element", () => {
  for (const hostile of [
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "**<img src=x onerror=alert(1)>**",
    "- <iframe src=javascript:alert(1)></iframe>",
    "`<script>`\n\n```html\n<script>alert(1)</script>\n```",
    "[<img src=x onerror=alert(1)>](https://example.test)",
    "<a href=\"javascript:alert(1)\">x</a>",
    "![x](javascript:alert(1))",
  ]) {
    const bad = tags(hostile).filter((tag) => ["script", "img", "iframe", "style", "svg", "object", "embed"].includes(tag));
    assert.deepEqual(bad, [], hostile);
    assert.ok(elements(renderMarkdown(hostile)).every((el) => !el.attributes || !Object.keys(el.attributes).some((name) => name.startsWith("on"))), hostile);
  }
  assert.match(textOf(renderMarkdown("<script>alert(1)</script>")), /<script>alert\(1\)<\/script>/);
});

test("a link goes only to http or https and opens with rel noopener noreferrer", () => {
  const [link] = links("see [the docs](https://example.test/a?b=1)");
  assert.equal(link.href, "https://example.test/a?b=1");
  assert.equal(link.target, "_blank");
  assert.match(link.rel, /noopener/);
  assert.match(link.rel, /noreferrer/);
  for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,<b>", "vbscript:x", "java\tscript:alert(1)", "//evil.test", "/relative/path"]) {
    assert.deepEqual(links(`[x](${bad})`), [], bad);
  }
});

test("lists, code and emphasis of a long answer are drawn, nesting does not run away", () => {
  const answer = ["Steps:", "", "1. one", "2. **two**", "", "- a", "- `b`", "", "```py", "print('<b>')", "```"].join("\n");
  const found = tags(answer);
  for (const tag of ["p", "ol", "ul", "li", "strong", "code", "pre"]) assert.ok(found.includes(tag), tag);
  assert.doesNotThrow(() => renderMarkdown("**".repeat(5000) + "*".repeat(5000) + "[".repeat(5000)));
  assert.doesNotThrow(() => renderMarkdown(`${"> ".repeat(500)}x\n${"- ".repeat(500)}x`));
});

test("a very long line costs little time and keeps its text", () => {
  const long = "word ".repeat(40_000);
  const started = Date.now();
  const drawn = renderMarkdown(long);
  assert.ok(Date.now() - started < 2000);
  assert.ok(textOf(drawn).length > 1000);
  const unclosed = `${"**a *b `c [d ".repeat(20_000)}`;
  const began = Date.now();
  renderMarkdown(unclosed);
  assert.ok(Date.now() - began < 3000);
});
