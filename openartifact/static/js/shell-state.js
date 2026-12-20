/* What the server wrote into the first HTML for the shell (templates/components/shell_state.html, web/shell_state.py): the answers of the STOP
 * switch, of the missed notifications and of the unseen startup findings, the same as their routes give. Each part is handed out ONCE (the first
 * to ask), so a later read, a reconnect or another event asks the server as it always did. A part the server left out (nobody acts, not the
 * operator, not readable) is `null`, and the caller asks for it. */
let block;

function read() {
  if (block !== undefined) return block;
  block = null;
  const node = typeof document === "undefined" || typeof document.getElementById !== "function" ? null : document.getElementById("shell-state");
  if (!node) return block;
  try {
    const parsed = JSON.parse(node.textContent);
    if (parsed && typeof parsed === "object") block = parsed;
  } catch {
    /* an unreadable block is as good as none: the page asks */
  }
  node.remove();
  return block;
}

/** The part `key` without taking it (the event stream reads the mark of the switch before the banner has taken its state). */
export function peekShellState(key) {
  const state = read();
  return state && state[key] !== undefined ? state[key] : null;
}

/** The part `key` (`stop`, `missed`, `findings`) the first time it is asked for, else `null`. */
export function takeShellState(key) {
  const state = read();
  if (!state || state[key] === undefined || state[key] === null) return null;
  const value = state[key];
  delete state[key];
  return value;
}

/** For tests: forget the block. */
export function resetShellState() {
  block = undefined;
}
