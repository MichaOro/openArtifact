/* The lazy chunks of the client: a name and the one module that starts it (its static closure comes with it). Data with literal paths,
 * so the module graph of the server (`ModuleGraph.lazy_edges`, `chunks_for`) can read every `import()` below. A chunk root is never
 * imported statically by a page; a new chunk is one line here; `css` names the stylesheets of static/css that load with it. A chunk is public static code: it carries no user or instance data. */
export const CHUNKS = {
  assistant: { load: () => import("../assistant/chunk.js") }, // the panel, the conversation, the history and the screen report (opened or intent)
  rules: { load: () => import("../tasks/chunks/rules.js") }, // the board's and a lane's settings window (opened or intent at the board menu)
  activity: { load: () => import("../tasks/chunks/activity.js"), css: ["history.css", "comments.css"] }, // the History and Comments tabs of the card window (when a card is shown)
  workbench: { load: () => import("../tasks/chunks/workbench.js") }, // the Workbench explorer and the draft's file choice (opened, or intent at the rail entry)
};
