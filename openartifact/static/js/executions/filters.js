/* The filters of the global execution list as a value that lives in the URL's query string, so a reload,
 * a shared link and the browser's Back button restore them.
 *
 * URL names are the API's: status, started_by (comma separated), pipeline, q, since, until, dry_run (only | exclude) and observed (only). `range`
 * (1h, 24h, 7d) is a relative since that is worked out when the list is fetched, so a reloaded link means
 * "the last 24 hours" again. `page_size` (tests) passes through untouched.
 *
 * `ended=system` shows only the executions the system ended without a stop by the owner (`end_cause=any`, ADR-106) and `unseen=1` of them only the
 * ones that were not acknowledged yet (`acknowledged=false`; it implies `ended`).
 *
 * The kind (`dryRun`): "exclude" (the real runs), "only" (the dry runs started by hand), "observed" (the runs of an observed pipeline, ADR-088). An observed
 * run is a dry run for the server, so "only" also asks it to leave the observed ones out (`observed=exclude`): the two kinds are apart in the list.
 *
 * `extra` (ADR-131, addendum 21) holds the filters other distributions add: { <query parameter>: [value...] }, each value in the address and
 * in the API's query as a repeated parameter of that name. Which names there are is told to `fromSearch` (the page learns it from the slot). */

import { assertBuiltins, BUILTIN_FILTERS, FILTERS_SLOT } from "./slots.js";

export const STATUSES = ["queued", "waiting", "running", "done", "failed", "stopped"];
export const ORIGINS = ["user", "api", "mcp", "system"];
export const DRY_RUN = ["only", "exclude", "observed"];
/** The names of the address that the built-in filters read (`fromSearch`); with any other name the page cannot tell before its parts are loaded
 * what the address asks for (a part of another distribution may add a filter of that name). */
export const BUILTIN_PARAMS = ["status", "started_by", "pipeline", "q", "range", "since", "until", "page_size", "observed", "dry_run", "ended", "unseen"];
export const RANGES = { "1h": 3600, "24h": 86400, "7d": 7 * 86400 };

/** The built-in filters as the factories of the client slot `openartifact.executions.filters`: they give nothing, the model below and the
 * filter bar (filter-bar.js) are what they do; the keys are the server's region's (slots.js). */
export const filterFactories = () => assertBuiltins(FILTERS_SLOT, Object.fromEntries(BUILTIN_FILTERS.map((key) => [key, () => undefined])), BUILTIN_FILTERS);

const csv = (value, allowed) => [...new Set((value ?? "").split(",").map((v) => v.trim().toLowerCase()))].filter((v) => allowed.includes(v));
const ordered = (values, allowed) => allowed.filter((v) => values.includes(v));

export class Filters {
  constructor({ status = [], startedBy = [], pipeline = "", q = "", range = "", since = "", until = "", pageSize = "", dryRun = "", ended = false, unseen = false, extra = {} } = {}) {
    this.status = ordered(status, STATUSES);
    this.startedBy = ordered(startedBy, ORIGINS);
    this.pipeline = pipeline.trim();
    this.q = q.trim();
    this.range = range in RANGES ? range : "";
    this.since = since;
    this.until = until;
    this.pageSize = pageSize;
    this.dryRun = DRY_RUN.includes(dryRun) ? dryRun : "";
    this.unseen = Boolean(unseen);
    this.ended = Boolean(ended) || this.unseen; // not acknowledged yet is a kind of ended by the system
    this.extra = Object.fromEntries(Object.entries(extra).map(([name, values]) => [name, [values].flat().map((v) => String(v).trim()).filter(Boolean)]).filter(([, values]) => values.length));
  }

  static fromSearch(search, extraParams = []) {
    const p = new URLSearchParams(search);
    return new Filters({
      status: csv(p.get("status"), STATUSES),
      startedBy: csv(p.get("started_by"), ORIGINS),
      pipeline: p.get("pipeline") ?? "",
      q: p.get("q") ?? "",
      range: p.get("range") ?? "",
      since: p.get("since") ?? "",
      until: p.get("until") ?? "",
      pageSize: p.get("page_size") ?? "",
      dryRun: p.get("observed") === "only" ? "observed" : (p.get("dry_run") ?? ""),
      ended: p.get("ended") === "system",
      unseen: p.get("unseen") === "1",
      extra: Object.fromEntries(extraParams.map((name) => [name, p.getAll(name)])),
    });
  }

  /** Does the address hold only names the built-in filters read? Then `fromSearch(search)` is what the page will ask for, parts or not. */
  static builtinOnly(search) {
    return [...new URLSearchParams(search).keys()].every((name) => BUILTIN_PARAMS.includes(name));
  }

  with(changes) {
    return new Filters({ ...this, ...changes });
  }

  /** Any narrowing at all (page_size is not one). */
  get active() {
    return this.activeCount > 0;
  }

  /** How many kinds of filter are set; shown on the disclosure of the phone layout. */
  get activeCount() {
    return [this.status.length, this.startedBy.length, this.pipeline, this.q, this.dryRun, this.ended, this.range || this.since || this.until, ...Object.keys(this.extra)].filter(Boolean).length;
  }

  /** since/until given by hand (a link or the API's names) rather than by a preset. */
  get custom() {
    return !this.range && Boolean(this.since || this.until);
  }

  /** The query string of the page's URL ("" when nothing is set). */
  toSearch() {
    const p = new URLSearchParams();
    if (this.status.length) p.set("status", this.status.join(","));
    if (this.startedBy.length) p.set("started_by", this.startedBy.join(","));
    if (this.pipeline) p.set("pipeline", this.pipeline);
    if (this.q) p.set("q", this.q);
    if (this.dryRun === "observed") p.set("observed", "only");
    else if (this.dryRun) p.set("dry_run", this.dryRun);
    if (this.ended) p.set("ended", "system");
    if (this.unseen) p.set("unseen", "1");
    if (this.range) p.set("range", this.range);
    else {
      if (this.since) p.set("since", this.since);
      if (this.until) p.set("until", this.until);
    }
    for (const [name, values] of Object.entries(this.extra)) for (const value of values) p.append(name, value);
    if (this.pageSize) p.set("page_size", this.pageSize);
    const text = p.toString();
    return text ? `?${text}` : "";
  }

  /** The query of the API call for the first page, or for the one after `cursor`. */
  toQuery({ limit, cursor = null, now = Date.now() } = {}) {
    const p = new URLSearchParams();
    if (this.status.length) p.set("status", this.status.join(","));
    if (this.startedBy.length) p.set("started_by", this.startedBy.join(","));
    if (this.pipeline) p.set("pipeline", this.pipeline);
    if (this.q) p.set("q", this.q);
    if (this.dryRun === "observed") p.set("observed", "only");
    else if (this.dryRun) p.set("dry_run", this.dryRun);
    if (this.dryRun === "only") p.set("observed", "exclude");
    if (this.ended) p.set("end_cause", "any");
    if (this.unseen) p.set("acknowledged", "false");
    const since = this.range ? new Date(now - RANGES[this.range] * 1000).toISOString() : this.since;
    if (since) p.set("since", since);
    if (!this.range && this.until) p.set("until", this.until);
    for (const [name, values] of Object.entries(this.extra)) for (const value of values) p.append(name, value);
    if (limit) p.set("limit", String(limit));
    if (cursor) p.set("cursor", cursor);
    return p;
  }

  /** Could this execution (as an event carries it) be in the list? false only when a filter surely excludes it;
   * the text search needs the artifact's title, which an event does not have, so it never excludes. */
  mayInclude(execution, now = Date.now()) {
    if (this.status.length && !this.status.includes(execution.status)) return false;
    if (this.startedBy.length && !this.startedBy.includes(execution.started_by)) return false;
    if (this.dryRun === "exclude" && execution.dry_run) return false;
    if (this.dryRun === "only" && (!execution.dry_run || execution.observed)) return false;
    if (this.dryRun === "observed" && !execution.observed) return false;
    if (this.ended && !execution.end_cause) return false;
    if (this.unseen && execution.acknowledged) return false;
    if (this.pipeline) {
      const name = (execution.pipeline_name ?? "").toLowerCase();
      if (execution.pipeline_id !== this.pipeline && !name.includes(this.pipeline.toLowerCase())) return false;
    }
    const started = new Date(execution.started_at).getTime();
    const since = this.range ? now - RANGES[this.range] * 1000 : this.since ? new Date(this.since).getTime() : null;
    if (since !== null && !Number.isNaN(since) && started < since) return false;
    if (!this.range && this.until && started > new Date(this.until).getTime()) return false;
    return true;
  }
}
