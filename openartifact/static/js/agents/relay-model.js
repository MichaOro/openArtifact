/* What a step says of the relay (ADR-184, 5.3): the counters the application kept for the run's token, as the step's detail holds them
 * (`detail.relay`: requests, refused, bytes_in, bytes_out). Pure logic; the view only draws the line. Only numbers are read, so nothing else
 * of the object can reach the page. Tests: tests/js/relay-line.test.mjs. */
import { formatBytes } from "../editor/sources-model.js";
import { t, tn } from "../i18n.js";

/** A counter as a whole number, 0 for what is no count (a missing value, a negative one, a text). */
const count = (value) => (Number.isFinite(value) && value > 0 ? Math.floor(value) : 0);

/** The one line: "Relay: 12 requests, 1 refused, 4.2 KiB sent, 1.1 MiB received"; `""` for a step that used no relay (an own connection, a free model). */
export function relayLine(relay) {
  if (!relay || typeof relay !== "object" || Array.isArray(relay)) return "";
  return t("agents.model.relay_used", {
    requests: tn("agents.model.relay_requests", count(relay.requests)),
    refused: count(relay.refused),
    sent: formatBytes(count(relay.bytes_in)),
    received: formatBytes(count(relay.bytes_out)),
  });
}
