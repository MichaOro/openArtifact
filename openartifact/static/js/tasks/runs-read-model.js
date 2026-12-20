/* The order between a read of every run and what happened to a run while the answer was on its way.
 *
 * A read of the runs says what the server had when it read them. A run that began, stopped or went in the meantime (a `run.updated` event, the page's
 * own start or stop, a `task.deleted` event) is newer than the answer, so the answer must not replace it; and a read asked before another one that was
 * applied already is older than what is shown. Nothing here touches the page: `merge` takes the runs that are shown and says which ones to show. */

/** @returns {{changed: (taskId: string) => void, begin: () => number, end: () => void, merge: (token: number, answer: object[], shown: Map<string, object>) => Map<string, object> | null}} */
export function createRunsReads() {
  let clock = 0; // the order of the reads that were asked and of the changes that were made
  let applied = 0; // the order of the newest read that was applied
  let reading = 0; // the reads that are on their way: the changes only matter to them
  const changedAt = new Map(); // task id -> the order of its newest change

  return {
    /** A run was told to the page (an event, the page's own start or stop) or went: it is newer than every read that is on its way. */
    changed(taskId) {
      if (reading) changedAt.set(taskId, ++clock);
    },
    /** A read is asked now: the token is its order. Call `end` once it has been applied or has failed. */
    begin() {
      reading += 1;
      clock += 1;
      return clock;
    },
    end() {
      reading -= 1;
      if (reading === 0) changedAt.clear();
    },
    /**
     * @param {number} token what `begin` gave when the read was asked
     * @param {{task_id: string}[]} answer
     * @param {Map<string, object>} shown the runs that are shown now, by task id
     * @returns the runs to show, or null when the answer is older than a read that was applied (nothing changes)
     */
    merge(token, answer, shown) {
      if (token < applied) return null;
      applied = token;
      const next = new Map(answer.map((run) => [run.task_id, run]));
      for (const [id, at] of changedAt) {
        if (at < token) continue;
        if (shown.has(id)) next.set(id, shown.get(id));
        else next.delete(id);
      }
      return next;
    },
  };
}
