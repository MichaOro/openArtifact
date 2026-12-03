/* The "Changes" tab of the detail panel of pipelines, actions, guards and agents (ADR-126), next to "Versions": the entries of the change log
 * of one object, newest first, in pages ("Load older" asks the route for the next page by its cursor). The rows are the timeline of the card's
 * history (history.css: round marker, actor in bold, time at the right) but have nothing of a card: no comment jump, no execution. Only
 * `textContent`. The data comes only from `GET /api/{pipelines|actions|guards|agents}/{id}/changes`; the event `definition.changed` for this
 * object reads the first page again, so an entry made while the tab is open appears without reloading.
 *
 *   renderChanges(body, {objectType, id}) -> fills the tab; the listener ends when the tab's body leaves the document
 */
import { make } from "../components/management-page.js";
import { setMarker } from "../tasks/history-marker.js";
import { fillTime } from "../tasks/history-row.js";
import { connectEvents } from "../tasks/events.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { actorName, concerns, isAssistant, markerOf, routeOf, sentenceOf, withFresh } from "./changes-model.js";

/** One row of the timeline for an entry. */
export function changeRow(entry) {
  const row = make("li", "history-event");
  row.dataset.kind = entry.kind;
  row.dataset.actor = entry.actor_kind;
  row.dataset.changeId = entry.id;
  setMarker(row, markerOf(entry));
  const body = make("div", "history-event__body");
  const text = make("span", "history-event__text");
  text.append(make("span", "history-event__actor", actorName(entry)), document.createTextNode(` ${sentenceOf(entry)}`));
  body.append(text);
  const time = make("time", "history-event__time");
  fillTime(time, entry.created_at);
  row.append(body, time);
  if (isAssistant(entry)) row.title = t("changes.by_assistant");
  return row;
}

/**
 * @param {HTMLElement} body the tab
 * @param {{objectType: "pipeline"|"action"|"guard"|"agent", id: string}} object
 */
export function renderChanges(body, { objectType, id }) {
  const list = make("ul", "history-list");
  list.dataset.changes = "";
  const empty = make("p", "mg-card__facts", t("changes.empty"));
  const failed = make("p", "mg-card__facts", t("changes.load_error"));
  const more = make("button", "button button--ghost button--sm", t("changes.load_older"));
  more.type = "button";
  more.dataset.changesOlder = "";
  const status = make("p", "mg-card__facts", t("graph_list.loading"));
  body.replaceChildren(status, list, empty, failed, more);

  let entries = [];
  let cursor = null;
  let older = false; // an older page was read: the cursor then belongs to it, not to the first page
  let loaded = false;

  const draw = () => {
    list.replaceChildren(...entries.map(changeRow));
    list.lastElementChild?.setAttribute("data-last", "");
    status.hidden = true;
    empty.hidden = !loaded || entries.length > 0;
    more.hidden = cursor === null;
    more.disabled = false;
  };
  const fail = () => {
    status.hidden = true;
    failed.hidden = false;
    more.disabled = false;
  };
  empty.hidden = failed.hidden = more.hidden = true;

  const first = async () => {
    const page = await request(routeOf(objectType, id));
    entries = withFresh(entries, page.items);
    if (!older) cursor = page.next;
    loaded = true;
    failed.hidden = true;
    draw();
  };
  first().catch(fail);

  more.addEventListener("click", async () => {
    more.disabled = true;
    try {
      const page = await request(routeOf(objectType, id, { before: cursor }));
      entries = withFresh(entries, page.items);
      cursor = page.next;
      older = true;
      draw();
    } catch {
      fail();
    }
  });

  // an entry for this object (only while the tab is on the page: a panel that was redrawn leaves its old tab behind)
  let opened = false;
  const stop = connectEvents({
    onClosed: () => {},
    onOpen: () => {
      if (!opened) opened = true; // the first call is the connection the tab joined; the page just read the entries
      else if (body.isConnected) first().catch(fail);
    },
    onEvent: (type, data) => {
      if (!body.isConnected) return stop();
      if (type === "definition.changed" && concerns(data, objectType, id)) first().catch(fail);
    },
  });
}
