/* The lazy chunks of the client: a name and the one module that starts it (its static closure comes with it). Data with literal paths,
 * so the module graph of the server (`ModuleGraph.lazy_edges`, `chunks_for`) can read every `import()` below. A chunk root is never
 * imported statically by a page; a new chunk is one line here. A chunk is public static code: it carries no user or instance data. */
export const CHUNKS = {
  assistant: { load: () => import("../assistant/chunk.js") }, // the panel, the conversation, the history and the screen report (opened or intent)
};
