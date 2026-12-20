/* Stand-ins for the board's windows and tabs that live in a lazy chunk (loading/registry.js). The page talks to the stand-in as it talked to the
 * real object; the chunk loads when the part is used (a window opens, a card is shown) and the real object is built once, with the markup that is
 * already on the page. What happens to a part that is not there yet follows its kind: a call that asks for it (open, show) starts the load and runs
 * when the chunk is there (once more after a retry of the alert); an event or a refresh for a part nobody has looked at is dropped, because
 * the part reads its data when it is first shown. */
import { loadWithAlert, watchIntent } from "../loading/lazy.js";

/** A window that opens on demand. `create(module)` builds the real window once; `calls` are the other methods that are forwarded when it exists. */
export function lazyWindow(chunk, create, calls = []) {
  let real = null;
  // resolves with what `run` returns; null (nothing ran) when the chunk failed: the alert offers the retry, which runs `run` then
  const use = (run) =>
    real
      ? run(real)
      : new Promise((resolve) => {
          void loadWithAlert(chunk, (module) => resolve(run((real ??= create(module))))).then((module) => module || resolve(null));
        });
  const stand = {
    get real() {
      return real;
    },
    open: (...args) => use((window) => window.open(...args)),
    /** Start the load when the user shows interest in `element` (hover, focus, pointer down): the chunk is there when the window opens. */
    watch: (element) => watchIntent(element, chunk),
  };
  for (const name of calls) stand[name] = (...args) => real?.[name](...args);
  return stand;
}

/** A tab of the card window: `show(task)` builds it (after the chunk is there), `hide()` forgets what was asked, the rest is forwarded when it exists. */
export function lazyTab(chunk, create, calls = [], queued = []) {
  let real = null;
  let shown = null;
  let afterLoad = [];
  const stand = {
    get real() {
      return real;
    },
    show(task) {
      shown = task;
      if (real) return real.show(task);
      return loadWithAlert(chunk, (module) => {
        real ??= create(module);
        if (shown) real.show(shown);
        for (const run of afterLoad) run(real);
        afterLoad = [];
      });
    },
    hide() {
      shown = null;
      afterLoad = [];
      real?.hide();
    },
  };
  for (const name of calls) stand[name] = (...args) => real?.[name](...args);
  // asked while the tab is on its way (the card window is open): it runs once the tab has been shown for that card
  for (const name of queued) {
    stand[name] = (...args) => {
      if (real) return real[name](...args);
      if (shown) afterLoad.push((tab) => tab[name](...args));
    };
  }
  return stand;
}
