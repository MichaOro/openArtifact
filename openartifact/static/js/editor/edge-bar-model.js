/* When the bar of a connection (a pencil and a bin, canvas.js) is shown. One rule for the pipeline and the action editor, which share the canvas:
 * the bar is there while the pointer is over its connection, while the pointer is over the bar itself (it hangs on the line, so the way from the line to
 * it must not close it), while the keys are on it, and for as long as its connection is selected. It is not there for anything else: a pointer that left
 * and a connection that is not selected leave no bar behind. */

/** Is the bar shown? `hovered`: the pointer is over a connection (or still within the grace time after leaving it); `selected`: a connection is selected;
 * `menuHovered`: the pointer is over the bar; `focused`: the keyboard focus (focus-visible) is on the bar. */
export function edgeBarVisible({ hovered = false, selected = false, menuHovered = false, focused = false } = {}) {
  return Boolean(hovered || selected || menuHovered || focused);
}

/** Which connection the bar belongs to, or null for none. The one under the pointer comes first, then the one the bar already stands on while the
 * pointer or the keys are on the bar, then the selected one. */
export function edgeBarTarget({ hoverId = null, selectedId = null, menuId = null, menuHovered = false, focused = false } = {}) {
  if (hoverId && edgeBarVisible({ hovered: true })) return hoverId;
  if (menuId && edgeBarVisible({ menuHovered, focused })) return menuId;
  return edgeBarVisible({ selected: Boolean(selectedId) }) ? selectedId : null;
}
