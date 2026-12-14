/* One step as a list item, shared by the History tab and the flow page of an execution. Everything
 * is text (textContent, never innerHTML): output, reasons and data come from what ran. The markup is
 * the #history-step-template (templates/components/history_step_template.html). */
import { agentFacts } from "../agents/model.js";
import { detailView, el } from "../agents/view.js";
import { attachCopy } from "../components/copy-button.js";
import { icon } from "../components/icons.js";
import { skipMarker } from "../components/skip-marker.js";
import { mockOfStep } from "../editor/mock-model.js";
import { formatBytes } from "../editor/sources-model.js";
import { request } from "../http.js";
import { formatDuration, secondsBetween, setChip } from "./history-format.js";
import { listFields } from "./list-model.js";
import { t, tn } from "../i18n.js";

const PORTS = { pass: t("tasks.history_step.pass"), fail: t("tasks.history_step.fail"), out: t("tasks.history_step.next"), not_pass: t("tasks.history_step.not_pass"), else: t("tasks.history_step.else") };

/** The name of the port a step left by: the If node's *Pass* is its own word (it is no *On Pass* of a step that worked), a rule of a Switch is its name when it has
 * one (the step's data holds it), the rest is as the map has it. */
export function portName(step) {
  if (step.kind === "if" && step.port === "pass") return t("tasks.history_step.if_pass");
  if (step.kind === "switch" && step.port === "none") return t("tasks.history_step.none");
  const rule = step.kind === "switch" ? (step.data?.cases ?? []).find((each) => each.case === step.port) : null;
  if (rule?.name) return rule.name;
  return PORTS[step.port] ?? step.port.replace(/^case_(\d+)$/, "Case $1");
}

/** How long a step took ("4 s"), null while it has not finished. */
export function stepDuration(step) {
  const seconds = secondsBetween(step.started_at, step.finished_at);
  return seconds == null || !step.finished_at ? null : formatDuration(seconds);
}

/** "On Pass", "Exit code: 0", "0.4 s" ... as one line. */
function stepFacts(step) {
  const facts = [step.port ? `Port: ${portName(step)}` : null, step.exit_code != null ? `Exit code: ${step.exit_code}` : null, stepDuration(step)];
  if (step.kind === "agent") facts.push(...agentFacts(step.data), ...handoverFacts(step.data), ...answerFacts(step.data)); // model, tokens and attempts at a glance, the documents handed over
  if (step.kind === "context") facts.push(...contextFacts(step.data)); // how full the package is
  if (step.kind === "repeat") facts.push(...repeatFacts(step.data)); // the measures of the rounds so far and why the loop stopped
  if (step.data?.output_truncated) facts.push(t("tasks.history_step.output_cut_at_limit_step"));
  if (step.attempts > 1) facts.push(t("tasks.history_step.tries_fact", { n: step.attempts })); // Retry on fail (ADR-073)
  return facts.filter(Boolean);
}

/** The reasons a Repeat leaves by its limit (`data.stop_reason`, engine/loops.py), each with a text. */
const STOP_REASONS = ["max_rounds", "no_progress", "time"];

/** "Measures: 3, 1" and "Stopped by: no progress" for a step of a Repeat (card #239): `data.metrics` (the measure at the end of every round so far) and
 * `data.stop_reason` (`max_rounds`, `no_progress` or `time`; another word is shown as it is). Nothing for data that is not a Repeat's. */
export function repeatFacts(data) {
  const facts = [];
  if (Array.isArray(data?.metrics) && data.metrics.length) facts.push(t("tasks.history_step.repeat_metrics", { values: data.metrics.join(", ") }));
  if (typeof data?.stop_reason === "string") facts.push(t("tasks.history_step.repeat_stopped", { reason: STOP_REASONS.includes(data.stop_reason) ? t(`tasks.history_step.stop_reason.${data.stop_reason}`) : data.stop_reason }));
  return facts;
}

/** "Handed over: Review" for an agent step whose Hand Over Tools accepted a document (ADR-080); the documents are in the data below. */
export function handoverFacts(data) {
  const names = data?.handovers ? Object.keys(data.handovers) : [];
  return names.length ? [t("tasks.history_step.handed_over", { names: names.join(", ") })] : [];
}

/** "Answer reported" or "Answer reported, corrected once" for an agent step with an answer format (ADR-085); the fields are in the data below. */
export function answerFacts(data) {
  if (!data || !data.answer_calls) return [];
  return [data.repaired ? t("tasks.history_step.answer_repaired") : t("tasks.history_step.answer_reported")];
}

/** "Package 5.1 KiB of 8 KiB (about 1,300 tokens)" for a Build Context step (ADR-078); nothing for data that is not its. */
export function contextFacts(data) {
  if (!data || !Array.isArray(data.included)) return [];
  return [t("tasks.history_step.context_size", { size: formatBytes(data.size_bytes), limit: formatBytes(data.limit_bytes), tokens: data.approx_tokens ?? 0 })];
}

/** The lines of what a Build Context step put in the package and what it left out, as text (the order of the sources). */
export function contextLines(data) {
  if (!data || !Array.isArray(data.included)) return null;
  const included = data.included.map((part) => {
    const of = part.available > part.items ? t("tasks.history_step.context_of", { items: part.items, available: part.available }) : t("tasks.history_step.context_all", { items: part.items });
    const cut = part.cut ? ` · ${t("tasks.history_step.context_cut", { n: part.cut })}` : "";
    return `${t(`editor.sources.source.${part.source}.label`)}: ${of} (${formatBytes(part.bytes)})${cut}`;
  });
  const omitted = (data.omitted ?? []).map((part) => `${t(`editor.sources.source.${part.source}.label`)}: ${part.reason}`);
  return { included, omitted };
}

/** What a Build Context step shows without being opened: what went into the package and what was left out, and why. */
function fillContext(box, step) {
  if (!box) return; // a page with an older template
  const lines = step.kind === "context" ? contextLines(step.data) : null;
  box.hidden = !lines;
  if (!lines) return;
  box.querySelector("[data-step-context-title]").textContent = t("tasks.history_step.context_in");
  const list = (selector, items) => box.querySelector(selector).replaceChildren(...items.map((text) => Object.assign(document.createElement("li"), { textContent: text })));
  list("[data-step-context-included]", lines.included);
  box.querySelector("[data-step-context-omitted-title]").textContent = lines.omitted.length ? t("tasks.history_step.context_left_out") : "";
  list("[data-step-context-omitted]", lines.omitted);
}

/**
 * Fill a copy of the step template.
 * @param {HTMLTemplateElement} template
 * @param {object} step
 * @param {Set<string>} open keys of the blocks (`<step id>:output`, `<step id>:data`) the user had opened
 * @param {{loadDetail?: (step: object) => Promise<object>}} [options] loadDetail: the step read alone, with its
 *   `detail` (an agent step's prompts and attempts are not part of any list; they are fetched when the block opens)
 */
export function fillStep(template, step, open = new Set(), { loadDetail = null } = {}) {
  const item = template.content.firstElementChild.cloneNode(true);
  item.dataset.stepId = step.id;
  item.dataset.outcome = step.outcome;
  item.dataset.kind = step.kind;
  item.style.setProperty("--depth", String(step.depth ?? 0));
  item.querySelector("[data-step-seq]").textContent = String(step.seq);
  item.querySelector("[data-step-kind-icon]").replaceChildren(icon(step.icon ?? "action"));
  item.querySelector("[data-step-name]").textContent = step.node_name ?? step.kind;
  item.querySelector("[data-step-kind]").textContent = step.kind;
  setChip(item.querySelector("[data-step-outcome]"), step.outcome);
  // why a failed step failed (ADR-112): the keyword a condition compares, shown as its short label with the keyword as the tooltip
  const kind = item.querySelector("[data-step-error-kind]");
  kind.hidden = !step.error_kind;
  if (step.error_kind) {
    kind.textContent = t(`error_kinds.${step.error_kind}`);
    kind.title = t("tasks.history_step.error_kind_title", { kind: step.error_kind });
    kind.dataset.errorKind = step.error_kind;
  }

  // the item of a For Each the step ran for (card #238): a word and its number, the first line of the group in the history says the rest
  const itemFlag = item.querySelector("[data-step-item]");
  if (itemFlag) {
    itemFlag.hidden = !Number.isInteger(step.item_index);
    itemFlag.textContent = itemFlag.hidden ? "" : t("tasks.history_step.item_flag", { index: step.item_index });
  }

  // the round of a Repeat the step ran in (card #239), the same way
  const roundFlag = item.querySelector("[data-step-round]");
  if (roundFlag) {
    roundFlag.hidden = !Number.isInteger(step.round);
    roundFlag.textContent = roundFlag.hidden ? "" : t("tasks.history_step.round_flag", { round: step.round });
  }

  const where = [step.stage_name, step.action_name].filter(Boolean).join(" › ");
  const whereEl = item.querySelector("[data-step-where]");
  whereEl.textContent = where;
  whereEl.hidden = !where;

  const facts = stepFacts(step);
  const factsEl = item.querySelector("[data-step-facts]");
  factsEl.textContent = facts.join(" · ");
  factsEl.hidden = facts.length === 0;

  const reason = item.querySelector("[data-step-reason]");
  // a step an observed run could not see (ADR-088) is passed: its line says so quietly, it is no reason of a failure
  const quiet = Boolean(step.data?.not_observable);
  reason.textContent = step.reason ? (quiet ? step.reason : t("tasks.history_step.reason_reason", { reason: step.reason })) : "";
  reason.hidden = !step.reason;
  if (quiet) reason.dataset.notObservable = "";
  else delete reason.dataset.notObservable;

  // the flow page leaves the output out and loads it when the block is opened (output_length says there is one)
  fillBlock(item.querySelector("[data-step-output]"), `${step.id}:output`, step.output, open, step.output || step.output_length > 0);
  item.querySelector("[data-step-truncated]").hidden = !step.output_truncated;
  const cliEnd = cliOutputEnd(step);
  const endBlock = item.querySelector("[data-step-cli-end]");
  if (endBlock) fillBlock(endBlock, `${step.id}:cli-end`, cliEnd, open, Boolean(cliEnd)); // a page with an older template has none
  const data = step.data == null ? "" : JSON.stringify(step.data, null, 2);
  fillBlock(item.querySelector("[data-step-data]"), `${step.id}:data`, data, open, Boolean(data));
  fillLists(item.querySelector("[data-step-lists]"), step, open);
  fillMock(item, step, loadDetail);
  fillSkip(item, step);
  fillContext(item.querySelector("[data-step-context]"), step);
  fillAgent(item.querySelector("[data-step-agent]"), step, open, loadDetail);
  fillTries(item.querySelector("[data-step-tries]"), step, open, loadDetail);
  return item;
}

/** The end of the output of the CLI an external agent step kept when it failed (`data.cli_output_end`, ADR-116): plain text, line breaks kept, shown as it is in a
 * folded block (text content, never markup). "" for a step that has none, a step that did not fail, or data that is no text. */
export function cliOutputEnd(step) {
  const text = step?.outcome === "fail" ? step.data?.cli_output_end : "";
  return typeof text === "string" ? text : "";
}

/** The lists in the data of a step (card #237): each field of `data` that is a list is a folded block "paths: 8 items" with the items numbered from 1, each cut at
 * 200 characters (tasks/list-model.js); the whole list stays in the data block below. Text only. A Build Context step has its own view. */
function fillLists(box, step, open) {
  if (!box) return; // a page with an older template
  const lists = step.kind === "context" ? [] : listFields(step.data);
  box.hidden = lists.length === 0;
  box.replaceChildren(
    ...lists.map((list) => {
      const details = el("details", "history-step__block");
      details.dataset.key = `${step.id}:list:${list.name}`;
      details.open = open.has(details.dataset.key);
      details.append(el("summary", null, tn("tasks.history_step.list_summary", list.count, { name: list.name })));
      const rows = el("ol", "history-step__items");
      for (const line of list.items) rows.append(el("li", null, line));
      details.append(rows);
      if (list.hidden) details.append(el("p", "field__help", t("tasks.history_step.list_more", { n: list.hidden })));
      return details;
    }),
  );
}

/** The skip marker beside the outcome of a step a dry run (or an observed run) skipped: the icon with what it would have done as its tooltip. The
 * wording of the step stays as it was; a mocked step never has it (ADR-086 addendum 3). */
function fillSkip(item, step) {
  const slot = item.querySelector("[data-step-skip]");
  if (!slot) return; // a page with an older template
  const marker = skipMarker(step);
  slot.replaceChildren(...(marker ? [marker] : []));
  slot.hidden = !marker;
}

/** The kinds that take no mock (the server refuses them as well). */
const NO_MOCK = new Set(["trigger", "output", "complete", "stage", "action", "pipeline", "if", "switch", "timer"]);

/** The *Mock* flag of a step that handed over a mock, and *Keep as mock* on a step with a real result: it sets that result as the mock of the node in the
 * current DRAFT of the action (ADR-087). A step a dry run skipped or mocked has no real result, so it offers nothing. */
function fillMock(item, step, loadDetail) {
  const flag = item.querySelector("[data-step-mock]");
  if (flag) flag.hidden = !step.data?.mock;
  const box = item.querySelector("[data-step-keep]");
  if (!box) return; // a page with an older template
  const real = !NO_MOCK.has(step.kind) && !step.data?.mock && !step.data?.dry_run && Boolean(step.definition_id) && Boolean(step.node_id);
  box.hidden = !real;
  if (!real) return;
  const note = box.querySelector("[data-step-keep-note]");
  box.querySelector("[data-step-keep-mock]").addEventListener("click", async () => {
    note.textContent = "";
    try {
      const full = loadDetail ? await loadDetail(step) : step; // the list may leave the output out
      await request(`/api/actions/${encodeURIComponent(step.definition_id)}/nodes/${encodeURIComponent(step.node_id)}`, { method: "PATCH", body: JSON.stringify({ mock: mockOfStep({ ...step, ...full }) }) });
      note.textContent = t("tasks.history_step.mock_kept");
    } catch (error) {
      note.textContent = t("tasks.history_step.mock_not_kept", { reason: error.detail ?? error.message });
    }
  });
}

/** A node that was tried again (*Retry on fail*, ADR-073) lists its tries when the block is opened: the failed ones with their
 * reason and time (the step's `detail.tries`, which a list does not carry), then how the last one ended. */
function fillTries(details, step, open, loadDetail) {
  if (!details) return; // a page with an older template
  const present = step.attempts > 1 && Boolean(loadDetail);
  details.hidden = !present;
  if (!present) return;
  details.dataset.key = `${step.id}:tries`;
  details.querySelector("[data-step-tries-summary]").textContent = t("tasks.history_step.tries_summary", { n: step.attempts });
  const body = details.querySelector("[data-step-tries-body]");
  let loaded = false;
  const load = async () => {
    if (loaded) return;
    loaded = true;
    body.replaceChildren(Object.assign(document.createElement("li"), { textContent: t("execution.flow_panel.loading") }));
    try {
      const failedTries = (await loadDetail(step)).detail?.tries ?? [];
      const rows = failedTries.map((one) => t("tasks.history_step.try_failed", { n: one.try, total: step.attempts, reason: one.reason, time: formatDuration(one.duration_ms / 1000) }));
      rows.push(step.outcome === "pass" ? t("tasks.history_step.try_passed", { n: step.attempts, total: step.attempts }) : t("tasks.history_step.try_failed_last", { n: step.attempts, total: step.attempts, reason: step.reason ?? "" }));
      body.replaceChildren(...rows.map((text) => Object.assign(document.createElement("li"), { textContent: text })));
    } catch {
      loaded = false;
      body.textContent = t("tasks.history_step.request_could_not_be_loaded");
    }
  };
  details.addEventListener("toggle", () => details.open && load());
  details.open = open.has(details.dataset.key);
  if (details.open) load();
}

/** The block of an agent step: what was sent and every attempt, loaded when it is opened. */
function fillAgent(details, step, open, loadDetail) {
  if (!details) return; // a page with an older template
  const files = step.kind === "script" && Array.isArray(step.data?.files) && step.data.files.length > 0; // a Code node's files (ADR-118)
  const present = (step.kind === "agent" || files) && Boolean(loadDetail);
  details.hidden = !present;
  if (!present) return;
  details.dataset.key = `${step.id}:agent`;
  details.querySelector("summary").textContent = files ? t("history_step.files_made") : t("history_step.request_prompts_inputs_attempts");
  const body = details.querySelector("[data-step-agent-body]");
  let loaded = false;
  const load = async () => {
    if (loaded) return;
    loaded = true;
    body.textContent = t("execution.flow_panel.loading");
    try {
      const detail = (await loadDetail(step)).detail;
      body.replaceChildren(files ? filesView(detail) : agentStepView(detail));
    } catch {
      loaded = false;
      body.textContent = t("tasks.history_step.request_could_not_be_loaded");
    }
  };
  details.addEventListener("toggle", () => details.open && load());
  details.open = open.has(details.dataset.key);
  if (details.open) load();
}

/** The block of an agent step: the request, and the file its long answer was handed on as (path, size, checksum; never the text, card #434). */
export function agentStepView(detail) {
  const view = detailView(detail);
  if (detail?.files?.length) view.append(filesView(detail));
  return view;
}

/** The files a Code node made, as its step's detail holds them: path, size and checksum, never the text (ADR-119). */
export function filesView(detail) {
  const wrap = el("div", "ag-detail");
  const files = detail?.files ?? [];
  if (!files.length) wrap.append(el("p", "ag-facts", t("agents.view.step_kept_no_detail")));
  for (const file of files) {
    wrap.append(el("p", "ag-facts", t("history_step.file_facts", { path: file.path, size: formatBytes(file.size), sha: String(file.sha256).slice(0, 12) })));
  }
  return wrap;
}

function fillBlock(details, key, text, open, present) {
  details.hidden = !present;
  details.dataset.key = key;
  details.open = open.has(key);
  const pre = details.querySelector("pre");
  pre.textContent = text;
  attachCopy(pre); // the whole output or data, however far the block has scrolled
}
