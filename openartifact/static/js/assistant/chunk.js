/* The assistant chunk (loading/registry.js): everything of the assistant that is not needed before the panel is opened, in the order it ran
 * as separate modules before: the panel (card #273), the conversation (#275), the history (#274) and the screen report (#289). The dock
 * (dock.js) and the state at start (early.js) stay with the page. */
import "./panel.js";
import "./chat.js";
import "./history.js";
import "./ui-context.js";
