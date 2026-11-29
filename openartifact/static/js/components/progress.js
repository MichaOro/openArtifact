/* The progress bar: a native `<progress>` (class `progress`, drawn by components.css) that says how much of a whole is done. It is a read-only picture,
 * never a control; the numbers are given as text next to it and in the accessible name. The card of a parent uses it for its children (ADR-109). */

/** A bar for `done` of `total` (a total of 0 is an empty bar). @param {string} label what assistive technology says ("3 of 5 child cards are done") */
export function progressBar(done, total, label) {
  const bar = document.createElement("progress");
  bar.className = "progress";
  setProgress(bar, done, total, label);
  return bar;
}

/** Change a bar made by `progressBar` (or written in a template with the class `progress`). */
export function setProgress(bar, done, total, label) {
  bar.max = Math.max(total, 1);
  bar.value = Math.min(Math.max(done, 0), bar.max);
  if (label) bar.setAttribute("aria-label", label);
}
