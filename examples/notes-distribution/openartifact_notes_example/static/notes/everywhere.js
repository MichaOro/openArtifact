/* A module that runs on every page with the shell (ADR-131, addendum 24): the slot `openartifact.shell.modules` calls the default export once
 * when the page loads. `ctx` is {t, request, key, uiApi}. It only leaves a mark on the page. */
export default function (ctx) {
  document.documentElement.dataset.notesSeen = ctx.key;
}
