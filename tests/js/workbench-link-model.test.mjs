/* A link to a file of a card's Workbench (card #578): which addresses are internal links (and which hostile ones are not), the address of the
 * application, and the Markdown link "Copy link" copies, read back by the Markdown of the application. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { installDocument, textOf, uninstallDocument } from "./support.mjs";

const { escapeLinkText, isWorkbenchPath, isWorkbenchRef, workbenchAddress, workbenchMarkdownLink, workbenchTarget } = await import(
  "../../openartifact/static/js/components/workbench-link-model.js"
);
const { parseInline, renderMarkdown } = await import("../../openartifact/static/js/components/markdown.js");

beforeEach(() => installDocument(["folder"]));
afterEach(() => uninstallDocument());

const ORIGIN = "https://oa.example";
const FILE = "0c1f8a52-6a3b-4f0e-9d2a-3b4c5d6e7f80";
const CARD = "9b8a7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d";

test("the address of the application and the download address of this instance name a card and one file by its id", () => {
  const app = workbenchTarget(`/artifacts/630/workbench/${FILE}`, ORIGIN);
  assert.deepEqual(app, { card: "630", file: FILE, path: `/artifacts/630/workbench/${FILE}` });
  assert.deepEqual(workbenchTarget(`${ORIGIN}/artifacts/630/workbench/${FILE}`, ORIGIN), app);
  assert.deepEqual(workbenchTarget(`/artifacts/${CARD}/workbench/${FILE}`, ORIGIN)?.card, CARD); // a card by its id too
  // a download address written before the address of the application existed opens the same window: its card is an id
  const old = { card: CARD, file: FILE, path: `/artifacts/${CARD}/workbench/${FILE}` };
  assert.deepEqual(workbenchTarget(`/api/tasks/${CARD}/workbench/${FILE}/download`, ORIGIN), old);
  assert.deepEqual(workbenchTarget(`${ORIGIN}/api/tasks/${CARD}/workbench/${FILE}/download`, ORIGIN), old);
  assert.deepEqual(workbenchTarget(`http://localhost:2909/artifacts/1/workbench/${FILE}`, "http://localhost:2909")?.card, "1"); // the port is part of the origin
  assert.equal(isWorkbenchPath(` /artifacts/1/workbench/${FILE} `), true); // the blanks around an address, as safeHref takes them
});

test("hostile and foreign addresses are no internal links", () => {
  const hostile = [
    `//evil.example/artifacts/1/workbench/${FILE}`, // protocol-relative: another host
    `/\\evil.example/artifacts/1/workbench/${FILE}`,
    `https://evil.example/artifacts/1/workbench/${FILE}`, // another origin with the same path
    `http://oa.example/artifacts/1/workbench/${FILE}`, // another scheme is another origin
    `https://oa.example:8443/artifacts/1/workbench/${FILE}`, // another port
    `HTTPS://oa.example/artifacts/1/workbench/${FILE}`, // an upper-case scheme
    `https://OA.example/artifacts/1/workbench/${FILE}`, // an upper-case host is not written as the browser writes it
    `https://user@oa.example/artifacts/1/workbench/${FILE}`, // a user in the address
    `https://oa.example/artifacts/1/../1/workbench/${FILE}`, // a path with ..
    `/artifacts/1/../1/workbench/${FILE}`,
    `/artifacts/1/workbench/../workbench/${FILE}`,
    `/artifacts/1%2Fworkbench/${FILE}`, // an encoded slash
    `/artifacts/1/workbench%2F${FILE}`,
    `/artifacts/1/workbench/${FILE.replace("-", "%2D")}`, // any encoded character
    `/artifacts/1/workbench/${FILE}?x=1`, // a query
    `${ORIGIN}/artifacts/1/workbench/${FILE}?`,
    `${ORIGIN}/artifacts/1/workbench/${FILE}#top`, // a fragment
    `/artifacts/1/workbench/${FILE}/`, // a slash more
    `/artifacts/1/workbench/${FILE.toUpperCase()}`, // an id is written in lower case
    `/artifacts/1/workbench/${FILE}0`, // an id that is too long
    "/artifacts/1/workbench/report.md", // a name is no id: a link never means a file by its name
    `/artifacts/0/workbench/${FILE}`, // no card has the number 0
    `/artifacts/012/workbench/${FILE}`,
    `/artifacts/1234567890/workbench/${FILE}`, // ten digits
    `/artifacts/x y/workbench/${FILE}`,
    `/api/tasks/12/workbench/${FILE}/download`, // the download address knows a card by its id only
    `/api/tasks/${CARD}/workbench/${FILE}`, // the text of a file, not its download
    `javascript:/artifacts/1/workbench/${FILE}`,
    `JavaScript:alert(1)//artifacts/1/workbench/${FILE}`,
    `data:text/html,/artifacts/1/workbench/${FILE}`,
    `artifacts/1/workbench/${FILE}`, // relative: no link
    `./artifacts/1/workbench/${FILE}`,
    "",
    null,
  ];
  for (const address of hostile) {
    assert.equal(workbenchTarget(address, ORIGIN), null, String(address));
    if (!String(address ?? "").startsWith("https://") && !String(address ?? "").startsWith("http://")) assert.equal(isWorkbenchPath(address), false, String(address));
  }
  // without an origin (no page) only the root-relative shapes are known
  assert.equal(workbenchTarget(`${ORIGIN}/artifacts/1/workbench/${FILE}`, null), null);
  assert.notEqual(workbenchTarget(`/artifacts/1/workbench/${FILE}`, null), null);
});

test("the board accepts from its address only a card number or id and a file id", () => {
  assert.equal(isWorkbenchRef("12", FILE), true);
  assert.equal(isWorkbenchRef(CARD, FILE), true);
  for (const [ref, file] of [["", FILE], ["12", ""], ["12", "report.md"], ["1/2", FILE], ["12", `${FILE}/x`], [null, null], ["0", FILE]]) {
    assert.equal(isWorkbenchRef(ref, file), false, `${ref} ${file}`);
  }
  assert.equal(workbenchAddress(12, FILE), `/artifacts/12/workbench/${FILE}`);
  assert.equal(workbenchAddress("a/b", "c d"), "/artifacts/a%2Fb/workbench/c%20d"); // never a path out of a value
});

test("Copy link copies a Markdown link with the file's path as its words and the address of this instance", () => {
  assert.equal(
    workbenchMarkdownLink({ path: "report.md", id: FILE }, 630, ORIGIN),
    `[report.md](https://oa.example/artifacts/630/workbench/${FILE})`,
  );
  assert.equal(workbenchMarkdownLink({ path: "out/a_b.md", id: FILE }, 7, ORIGIN), `[out/a\\_b.md](https://oa.example/artifacts/7/workbench/${FILE})`);
  assert.equal(escapeLinkText("a]b[c*d_e~f`g|h\\i (j).md"), "a\\]b\\[c\\*d\\_e\\~f\\`g\\|h\\\\i (j).md");
});

test("a copied link reads back as one internal link whose words are the file's path, whatever marks the name holds", () => {
  for (const path of ["report.md", "a]b.md", "[draft].md", "x[y.md", "*bold*.md", "__init__.py", "~~gone~~.txt", "`code`.md", "a|b.csv", "back\\slash.txt", "notes/2026_12_12.md"]) {
    const copied = workbenchMarkdownLink({ path, id: FILE }, 630, ORIGIN);
    const nodes = parseInline(copied);
    assert.equal(nodes.length, 1, `${path}: ${JSON.stringify(nodes)}`);
    assert.equal(nodes[0].type, "link", path);
    const drawn = renderMarkdown(copied, { origin: ORIGIN });
    const [paragraph] = drawn.children;
    const [anchor] = paragraph.children;
    assert.equal(anchor.className, "md-link md-link--workbench", path);
    assert.equal(textOf(anchor), path, path); // the words, as the name is
    assert.equal(anchor.dataset.workbenchFile, FILE);
    assert.equal(anchor.dataset.workbenchCard, "630");
  }
});

// ── drawn by the Markdown of the application ──────────────────────────────────────────────────────────────────────

/** The anchors of a drawn fragment. */
function anchors(node, found = []) {
  if (typeof node !== "object" || node === null) return found;
  if (node.tagName === "a") found.push(node);
  for (const child of node.children ?? []) anchors(child, found);
  return found;
}

test("an internal link stays in this window, carries the card and the file, and shows the Workbench's icon and the address as written", () => {
  const written = `${ORIGIN}/artifacts/630/workbench/${FILE}`;
  const [a] = anchors(renderMarkdown(`see [the **report**](${written})`, { origin: ORIGIN }));
  assert.equal(a.className, "md-link md-link--workbench");
  assert.equal(a.href, `/artifacts/630/workbench/${FILE}`);
  assert.equal(a.title, written);
  assert.equal(a.target, undefined); // no new tab
  assert.equal(a.rel, undefined);
  assert.deepEqual({ ...a.dataset }, { workbenchCard: "630", workbenchFile: FILE });
  assert.equal(a.children[0].iconName, "folder");
  assert.equal(a.children[0].attributes["aria-hidden"], "true");
  assert.equal(textOf(a), "the report"); // the words are text; bold inside stays an element of text
  // a bare address of this instance is one too; the old download address as well
  assert.equal(anchors(renderMarkdown(`at ${written} now`, { origin: ORIGIN }))[0].className, "md-link md-link--workbench");
  const old = anchors(renderMarkdown(`[r](/api/tasks/${CARD}/workbench/${FILE}/download)`, { origin: ORIGIN }))[0];
  assert.equal(old.href, `/artifacts/${CARD}/workbench/${FILE}`);
  assert.equal(old.title, `/api/tasks/${CARD}/workbench/${FILE}/download`);
});

test("the same path on another origin is an ordinary link to a new tab; other relative paths and hostile addresses stay text", () => {
  const [foreign] = anchors(renderMarkdown(`[r](https://evil.example/artifacts/630/workbench/${FILE})`, { origin: ORIGIN }));
  assert.equal(foreign.className, "md-link");
  assert.equal(foreign.target, "_blank");
  assert.equal(foreign.rel, "noopener noreferrer nofollow");
  assert.equal(foreign.dataset.workbenchFile, undefined);
  for (const text of [
    "[r](/artifacts/630)",
    "[r](/api/tasks/x/workbench)",
    `[r](artifacts/630/workbench/${FILE})`,
    `[r](//evil.example/artifacts/630/workbench/${FILE})`,
    `[r](/artifacts/630%2Fworkbench/${FILE})`,
    `[r](/artifacts/630/../630/workbench/${FILE})`,
    `[r](javascript:/artifacts/630/workbench/${FILE})`,
    `[r](data:text/html,/artifacts/630/workbench/${FILE})`,
    `/artifacts/630/workbench/${FILE}`, // a bare path is no link, as before
  ]) {
    const drawn = renderMarkdown(text, { origin: ORIGIN });
    assert.deepEqual(anchors(drawn), [], text);
    assert.equal(textOf(drawn), text, text);
  }
  // without the origin of a page an absolute address is an ordinary link
  assert.equal(anchors(renderMarkdown(`[r](${ORIGIN}/artifacts/630/workbench/${FILE})`))[0].target, "_blank");
  // the first words of a card on the board draw no link at all
  assert.deepEqual(anchors(renderMarkdown(`[r](/artifacts/630/workbench/${FILE})`, { plain: true, origin: ORIGIN })), []);
});

test("a backslash makes a mark literal in the words of a link only; elsewhere it stays as written", () => {
  const [a] = anchors(renderMarkdown("[a\\]b \\*c\\* d\\_e](https://x.test)"));
  assert.equal(textOf(a), "a]b *c* d_e");
  assert.equal(textOf(renderMarkdown("x\\]y \\[z and C:\\temp")), "x\\]y \\[z and C:\\temp"); // outside a link a backslash stays (ADR-077)
  assert.equal(textOf(renderMarkdown("[C:\\temp](https://x.test)")), "C:\\temp"); // a backslash before a letter is a backslash
});

// ── followed in the page ──────────────────────────────────────────────────────────────────────────────────────────

const { followWorkbenchLinks } = await import("../../openartifact/static/js/components/markdown.js");

function clickOn(link, more = {}) {
  let prevented = false;
  return {
    event: { button: 0, defaultPrevented: false, target: { closest: (selector) => (selector === "a[data-workbench-file]" ? link : null) }, preventDefault: () => (prevented = true), ...more },
    prevented: () => prevented,
  };
}

test("a plain click on an internal link opens it in the page; a click with a modifier or on another link is the browser's", () => {
  let handler = null;
  const root = { addEventListener: (type, fn) => type === "click" && (handler = fn) };
  const opened = [];
  followWorkbenchLinks((target) => opened.push(target), root);
  const link = { dataset: { workbenchCard: "630", workbenchFile: FILE } };
  const plain = clickOn(link);
  handler(plain.event);
  assert.deepEqual(opened, [{ card: "630", file: FILE }]);
  assert.equal(plain.prevented(), true);
  for (const more of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { defaultPrevented: true }]) {
    const click = clickOn(link, more);
    handler(click.event);
    assert.equal(click.prevented(), false, JSON.stringify(more));
  }
  const other = clickOn(null);
  handler(other.event);
  assert.equal(other.prevented(), false);
  assert.equal(opened.length, 1);
});
