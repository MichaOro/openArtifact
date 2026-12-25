/* The chunks of the pages: each one is a module (and the stylesheets that only it needs) that loads when its window is opened, or on intent at its
 * control, and never at the first paint. Every `import("...")` of the pages is named here. A chunk is public static code and carries no data. */
import { chunk } from "./lazy.js";

const css = (name) => new URL(`../../css/${name}.css`, import.meta.url).href;

export const cardRules = chunk([css("rule-builder")], () => import("../tasks/card-rules-dialog.js"));
export const cardTabs = chunk([css("history"), css("comments")], () => import("../tasks/card-tabs.js"));
export const workbench = chunk([], () => import("../tasks/workbench-chunk.js"));
export const archive = chunk([], () => import("../tasks/archive-view.js"));
export const childrenOverlay = chunk([], () => import("../tasks/children-overlay.js"));
export const fieldsEditor = chunk([], () => import("../artifact-fields/fields-editor.js"));
export const answerWindows = chunk([], () => import("../tasks/answer-windows.js"));
export const processing = chunk([], () => import("../tasks/processing.js"));
