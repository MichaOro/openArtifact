/* The start of the graph editor, without the page: what is asked for at once and what the drawing waits for. The page (editor-main.js) hands in
 * the steps. */

/**
 * Ask for the graph, the node kinds and the agent names in the same turn: none needs another one's answer, only drawing needs them all. When the
 * kinds and names are there the parts of the editor are loaded, the editor is built and loads (it reads the graph that is already on its way).
 * A graph that fails is the editor's to show when it loads; kinds or names that fail fail the start.
 *
 * @param {object} steps
 * @param {() => Promise<unknown>} steps.askGraph sends the request of the graph (the editor's first load reads that one)
 * @param {() => Promise<unknown>} steps.loadTypes
 * @param {() => Promise<unknown>} steps.loadNames
 * @param {() => Promise<object>} steps.loadParts
 * @param {(parts: object) => {load: (options: {fit: boolean}) => Promise<unknown>}} steps.build
 */
export async function startEditor({ askGraph, loadTypes, loadNames, loadParts, build }) {
  askGraph().catch(() => {}); // the editor's load reads the answer and shows a failure; none is "unhandled" while the kinds are still on their way
  await Promise.all([loadTypes(), loadNames()]);
  const parts = await loadParts();
  return build(parts).load({ fit: true });
}
