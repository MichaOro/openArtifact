/* The "Interfaces" section of the provider dialog (ADR-184): pure helpers, no DOM, so a test can read them
 * (tests/js/provider-interfaces.test.mjs). A provider offers the interface its own address implies (OpenAI chat) and may state a
 * second one, Anthropic Messages, with its address and the form its key takes. The address is the one `ANTHROPIC_BASE_URL` would
 * take: the base address without its trailing `/v1`. */
import { isPlainHttp } from "./model.js";

export const OPENAI_CHAT = "openai_chat";
export const MESSAGES = "anthropic_messages";
/** The names a provider can state besides its own address, in the order they are shown. */
const STATED = [MESSAGES];
/** How the key goes to an address; the first is the default (the order of the server's list). */
export const KEY_HEADERS = ["bearer", "x-api-key"];

const URL_PARTS = /^(https?:\/\/[^/?#\s]+)((?:\/[^?#\s]*)?)$/i;

/** The address offered for Anthropic Messages: the base address of the provider without its trailing `/v1` (a path segment, not a
 * host that happens to be called v1). Nothing (the empty text) while the base address is not an http or https address. */
export function suggestMessagesAddress(baseUrl) {
  const found = URL_PARTS.exec(String(baseUrl ?? "").trim());
  if (!found) return "";
  return found[1] + found[2].replace(/\/+$/, "").replace(/\/v1$/i, "");
}

const withoutSlash = (text) => String(text ?? "").trim().replace(/\/+$/, "");

/** What to offer the user to confirm: the suggestion, unless the field holds it already (the empty text: nothing to offer). */
export function offeredAddress(baseUrl, current) {
  const offered = suggestMessagesAddress(baseUrl);
  return offered && offered !== withoutSlash(current) ? offered : "";
}

/** The `interfaces` of the API request from the two fields; no address, no entry (the server takes it as "none"). */
export function interfacesFrom({ address, keyHeader }) {
  const base_url = String(address ?? "").trim();
  if (!base_url) return {};
  return { [MESSAGES]: { base_url, key_header: KEY_HEADERS.includes(keyHeader) ? keyHeader : KEY_HEADERS[0] } };
}

/** What the fields show for a provider (`null`: a new one): the stated address and key form, or an empty address and the default form. */
export function fieldsOf(provider) {
  const entry = provider?.interfaces?.[MESSAGES];
  return {
    address: entry?.base_url ?? "",
    keyHeader: KEY_HEADERS.includes(entry?.key_header) ? entry.key_header : KEY_HEADERS[0],
  };
}

/** The interfaces a provider offers, by name: its own address always, then the stated ones the page knows. */
export function interfaceNames(provider) {
  const stated = provider?.interfaces ?? {};
  return [OPENAI_CHAT, ...STATED.filter((name) => name in stated)];
}

/** Whether the owner's confirmation of an unencrypted connection is needed: one confirmation covers every address of the provider. */
export function needsHttpConfirmation(baseUrl, messagesAddress) {
  return isPlainHttp(baseUrl) || isPlainHttp(messagesAddress);
}
