/* Load a chunk of the page once: a module and the stylesheets it needs, on intent or when it is first used.
 *
 * `lazy(load)` returns `get()`: the first call starts `load`, every call before it settled gets the same promise, and a failure clears it, so the
 * next call tries again (the caller says the failure to the person and does the next thing when they ask again). `lazyPart` is the same for an
 * object a page builds from a chunk and calls at once: its calls wait for the chunk. A chunk is public static code; it never carries data. */

/** @template T @param {() => Promise<T>} load @returns {() => Promise<T>} */
export function lazy(load) {
  let promise = null;
  return () => {
    promise ??= Promise.resolve()
      .then(load)
      .catch((error) => {
        promise = null; // a failed load is tried again by the next call
        throw error;
      });
    return promise;
  };
}

const sheets = new Map();

/** The stylesheet at `url`, once: resolved when it is applied, rejected (and forgotten, so the next call tries again) when it cannot be loaded. */
export function stylesheet(url) {
  if (!sheets.has(url)) {
    const loaded = new Promise((resolve, reject) => {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = url;
      link.addEventListener("load", () => resolve(), { once: true });
      link.addEventListener(
        "error",
        () => {
          link.remove();
          sheets.delete(url);
          reject(new Error(`stylesheet ${url} could not be loaded`));
        },
        { once: true },
      );
      document.head.append(link);
    });
    sheets.set(url, loaded);
  }
  return sheets.get(url);
}

/** A chunk: its stylesheets (urls) and its module, loaded together; the module is what `get()` resolves to. */
export function chunk(styles, importModule) {
  return lazy(async () => {
    const [module] = await Promise.all([importModule(), ...styles.map(stylesheet)]);
    return module;
  });
}

/**
 * An object that is built from a chunk, used at once by code that cannot wait: a call on it loads the chunk (unless the method is `quiet`), waits
 * for it and runs on the real object. `quiet` methods are dropped while the chunk is not loaded (they only tell an open window what changed); the
 * rest of the calls run in the order they were made. The methods return nothing: whoever needs an answer awaits `ready()`.
 * @param {() => Promise<object>} build makes the real object (once)
 * @param {{quiet?: string[], onError?: (error: Error) => void}} [options]
 */
export function lazyPart(build, { quiet = [], onError = () => {} } = {}) {
  const get = lazy(build);
  let real = null;
  let started = false;
  let chain = Promise.resolve();
  const call = (name, args) => {
    if (real) return void real[name](...args); // loaded: as if it never was lazy
    if (!started && quiet.includes(name)) return;
    started = true;
    chain = chain
      .then(get)
      .then((object) => {
        real = object;
        object[name](...args);
      })
      .catch((error) => {
        started = false;
        onError(error);
      });
  };
  return new Proxy(
    { ready: () => get().then((object) => (real = object)), load: get },
    { get: (own, name) => (name in own ? own[name] : (...args) => call(String(name), args)) },
  );
}
