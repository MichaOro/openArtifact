# ADR-145: The action *Notify* tells that a rule was executed

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-143](143-notifications-are-temporary-events-the-page-shows-for-a-while.md) (a guard that notified stands for the ending of its run), [ADR-052](052-retention-rules-and-rule-builder.md) (a rule has actions), [ADR-060](060-guards.md) (the consequence *Notify* is built), [ADR-071](071-card-rules.md) (the action *Notify*)  
**Amended by:** —  
**Implemented in:** `openartifact/rules/catalog.py` (`notify` for `lane`, `board`, `retention` and `guard`), `openartifact/notifications.py` (`Notifications.rule_executed`, `NOTIFIED`), `openartifact/tasks/card_rules.py` (`ACTING`, `Notice`, `notices_for`, `tell`), `openartifact/tasks/card_sweeper.py` (`Plan.notices`), `openartifact/tasks/service.py` (`sweep`, `_tell_rules`), `openartifact/tasks/lane_entry.py`, `openartifact/tasks/rule_moves.py` (`Pick.notify`), `openartifact/engine/retention.py` (`Action`, `Rule.actions`, `matching_of`), `openartifact/engine/history.py` (`Changes.rules_executed`, `note_rules`, `_guard_told`), `openartifact/engine/storage.py` (`clean`), `openartifact/guards/monitor.py` (`_notify`, `Hooks.notify`), `openartifact/engine/runner.py` (`_GuardHooks.notify`), `openartifact/static/js/components/rule-model.js` (`lackOf`), `openartifact/static/js/tasks/card-rules-schema.js`, `openartifact/static/js/executions/retention-dialog.js`  
**Affected chapters:** [API reference](../../guides/api-reference.md), [Guards](../../guides/guards.md), [Execution history](../../guides/execution-history.md), [UI catalog](../../guides/ui-catalog.md), [handbook: board and cards](../../handbook/board-and-cards.md)

## 1. Context

The notifications of ADR-143 are a place to tell the user something short while they work elsewhere. The rules of the application (the rules of a lane and of the board,
ADR-071; the retention rules, ADR-052; the guards, ADR-060) act on their own, in the background, and the user finds out by looking. They should be able to say
*tell me when this rule runs*. The guard consequence `notify` was declared in the catalog as not available until notifications existed.

## 2. Decision

**One action, in all four families.** *Notify* is a consequence of the schemas `lane`, `board`, `retention` and `guard` (`rules/catalog.py`); in the guard schema it
is available now. It has no settings: no type, no text, no choice of a language. The server's validation of each family offers it where it lists its actions.

**What it says.** One notification per execution of the rule, always of the type `success` (a rule that is executed is a success): the kind `rule.executed` with the
rule's name (`Rule "Tidy up" was executed`) or, for a rule without a name, `rule.executed_unnamed` with its place in its list (`Rule 2 was executed`). The place is counted
from one in the list of the rule's own place (the lane's rules or the board's), the way the list of rules shows an unnamed rule (`components.rule_set.rule`), so the
box says what the list says. The page words both kinds in its own language from kind and params (`notifications.rule.executed*`), the English text is the fallback. It never says what the rule
did and carries no count, no title, no text of a card and no secret: only the name of the rule and the link.

**Where a rule is executed.** A rule is executed when its action is carried out, not when its condition happens to hold: the marks of the card rules (*Set card as done*,
*Add a mark*, *Remove a mark*, *Colour*, *Format*, *Lane meaning*) are derived whenever a card is read and are never executed at a moment, so a rule with only marks has nothing to tell about.
Each family has **one place** where the execution is known:

| Family | The execution | Link |
|---|---|---|
| Lane and board rules, *Hide the card* and *Delete the archived card* | `TaskService.sweep` after the sweeper's plan was carried out (`Plan.notices`); a dry sweep tells nothing | the card; the board for a deleted card |
| Lane and board rules, *Move card to lane* | `RuleMover.run` after the move was made (`Pick.notify`) | the card |
| Lane rules, *Set the state* and *Labels* | `lane_entry.apply` when a card enters the lane; the notice waits in `session.info` until the caller has committed (`TaskService._tell_rules`) | the card |
| Retention rules | `ExecutionHistory.apply_rules` (and the data storage pass, `storage.clean`) through `note_rules`, published with the other changes of the transaction | the executions |
| Guards | `_notify`, the consequence handler of the monitor, through the hook `notify` of the run | the execution (`/artifacts/<number>/executions/<id>`) |

So a rule with *Notify* also has an action of the first four rows (`card_rules.ACTING`), a retention rule has *Delete the execution* (422 otherwise, and the editors say so before saving and
keep *Save* off). A card rule that fires for thirty cards sends thirty notifications; the stack of the shell caps what is shown ("+N more", ADR-143). A retention run (one application of the
rules) is **one** execution of a rule, however many executions it deleted. A rule that is off is not executed and sends nothing. A card that is hidden (technical) and a dry run
send nothing.

**Retention rules have several actions.** The first shape of a retention rule has one `action`; a rule now has `actions` (at most two: `delete` and `notify`, each once, each with empty `params`
because the editor sends them). The first shape is still read, and a rule with one action without settings is still written the way it was, as `action` alone; with several, `actions` is
written beside `action` (the first of them). The rule editor of the retention dialog turns the option `multipleActions` on like the card rules do.

**A guard that notified stands for the ending of its run.** The consequence `notify` records its firing (`consequence: notify`, `outcome: continue`, `detail: notified`) and lets the run go
on. `ExecutionHistory.close` asks the execution's own `guard_state`, where the firings are kept, whether such a firing exists; when it does the ending of that run is not told
(ADR-143 sends `execution.done`, `.failed` or `.stopped`): the box of the guard is the only one. Nothing is added to the execution table and no migration is needed. A guard whose
notification could not be sent (`detail: could not notify`) does not count: the ending is told as before.

**Never a failure.** `Notifications.rule_executed` swallows every error (logged at debug) and says whether it sent; a rule never fails, and a run never stops, because a box could not be shown.

## 3. Consequences

- The user can hear about the rules they care about without looking: archived, moved, cleaned up, a guard that fired.
- A rule has to name its own action to be told about. A rule with only marks cannot notify (422, "Notify needs another action that is carried out on a card"). Telling *when a mark appears on a card*
  or *when a card has stood for N days* (a notification on a condition that becomes true, with a memory of what was told) is a different feature and is not part of this decision.
- The retention rules' `action` is a convenience that stays for readers of the first shape; `actions` is the shape that grows.
- The golden files of the routes (descriptions), the MCP tools and the assets change with it; there is no new route and no migration.
