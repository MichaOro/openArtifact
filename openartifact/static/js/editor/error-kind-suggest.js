/* The error kinds offered as the value of a comparison (ADR-112): a native list (datalist) joined to the text field of a setting that is compared
 * with `${(Node).error_kind}`. The list comes from the server (GET /api/error-kinds: the one list of keywords), the labels from the language files;
 * the model (error-kinds-model.js) says which settings offer it. Free text stays possible. */
import { request } from "../http.js";
import { t } from "../i18n.js";
import { kindOptions, offersErrorKinds } from "./error-kinds-model.js";

const LIST_ID = "error-kinds-list";
let kinds = null;

/** The error kinds the server names (`[{kind, description}]`), asked once; an empty list when they cannot be fetched (a hint only). */
export function loadErrorKinds() {
  kinds ??= request("/api/error-kinds").catch(() => {
    kinds = null; // asked again next time
    return [];
  });
  return kinds;
}

/** The datalist element of the page, made once and filled when the kinds are there. */
function listElement() {
  let list = document.getElementById(LIST_ID);
  if (list) return list;
  list = document.createElement("datalist");
  list.id = LIST_ID;
  list.setAttribute("aria-label", t("editor.error_kind_suggest.label"));
  document.body.append(list);
  loadErrorKinds()
    .then((found) => {
      for (const { value, label } of kindOptions(found, (kind) => t(`error_kinds.${kind}`))) {
        const option = document.createElement("option");
        option.value = value;
        option.label = label;
        list.append(option);
      }
    })
    .catch(() => list.remove());
  return list;
}

/**
 * Offer the error kinds for a text field when its setting is compared with an error kind. Decided at every focus, from the node's config as it is then,
 * because the text it is compared with may have changed meanwhile.
 * @param {HTMLInputElement|HTMLTextAreaElement} input
 * @param {{config?: object}} node
 * @param {{key: string}} setting
 */
export function suggestErrorKinds(input, node, setting) {
  if (!(input instanceof HTMLInputElement)) return;
  input.addEventListener("focus", () => {
    if (offersErrorKinds(node.config, setting.key)) {
      listElement();
      input.setAttribute("list", LIST_ID);
    } else input.removeAttribute("list");
  });
}
