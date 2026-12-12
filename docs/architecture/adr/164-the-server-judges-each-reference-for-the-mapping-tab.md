# ADR-164: The server judges each reference for the Mapping tab

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-162](162-the-mapping-tab-tells-a-broken-reference-from-one-that-does-not-fit.md) (the tab no longer judges alone: where the server's check has a verdict on a reference it wins), [ADR-082](082-references-by-id-and-the-publish-check.md) (the entries of the check say which reference they are about)  
**Amended by:** [ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) (the words for `output_missing` and `placement_no_contract`: a placement's outputs), [ADR-177](177-inputs-of-a-guard-action-are-mapped-where-the-guard-is-attached.md) (an entry can be about a guard's place, `guard:<attachment id>`)  
**Implemented in:** `openartifact/graph/preflight.py` (`FindingReference`, `FLOW_CODES`, `Finding.reference`, `check(..., references_only=True)`), `openartifact/graph/schemas.py` (`FindingReferenceRead`, `FindingRead.reference`), `openartifact/api/graphs.py` (`GET .../check?scope=references`), `openartifact/static/js/editor/mapping-server-model.js`, `mapping-validity-model.js` (`brokenOf`, `verdictOf`), `mapping-details.js` (`verdictWords`), `editor.js` (`#askTheCheck`, `#mapFacts`), `api.js` (`checkReferences`), `openartifact/i18n/locales/*.json` (`editor.mapping_validity.broken.node_missing_named`), `tests/test_preflight.py`, `tests/js/mapping-server-model.test.mjs`, `tests/js/mapping-validity-model.test.mjs`, `tests/js/mapping-details.test.mjs`, `tests/e2e/test_mapping_validity.py`; no migration, no new route (a query parameter and an optional field)  
**Affected chapters:** [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

Builds on [ADR-162](162-the-mapping-tab-tells-a-broken-reference-from-one-that-does-not-fit.md): the Mapping tab judges each reference on the client. This is the step it left open, the server's own verdict for each reference.

## 1. Context

The tab asks whether a mapping is still valid: does the reference point to a node and a value that are there, and does the type fit. It does not ask whether the nodes run in the right order; that stays with Definition and the check before publishing.

ADR-162 judged on the client alone, and that has two limits. A name written as `${(Name).x}` or `${node.KEY.x}` that no node of the action has may still be a node of another action, which the editor cannot see, so the tab left it unmarked. And the editor holds one fact of the server's that no manifest carries: the keys an agent's data always has (`AGENT_OWN_DATA`, mirrored from `RESERVED_NAMES["agent_data"]`), which can drift.

The server's check (`GET .../check`, `openartifact/graph/preflight.py`) can see other actions, but its answer named the node that holds a reference and quoted the reference only inside a free message. A client could not tell which reference an entry was about.

## 2. Which entries of the check are about a reference

Every entry the check makes while it reads the texts of a node's settings (`check_node`) is about a reference, and the check knows which one: the setting it stands in, the text as written and, when it names one, the node. Entries made elsewhere are not.

| Entries | About a reference? | What identifies it |
|---|---|---|
| `node_missing` (an id, or a name that no node of any action has), `reference_unknown_node` (a readable name that names no node, or more than one), `name_ambiguous`, `reference_malformed` | yes, **data** | setting, text; the node only for an id |
| `node_no_result`, `node_no_files`, `file_not_handed`, `file_name_varies`, `not_a_list`, `output_missing`, `placement_no_contract` | yes, **data** | setting, text, the node |
| `card_field_missing`, `input_missing`, `variable_unknown`, `secret_missing`, `reference_unterminated` | yes, **data**, but not a mapping between nodes | setting, text |
| `node_not_before`, `loop_later_in_branch`, `loop_outside`, `node_elsewhere` | yes, **flow** | setting, text, the node |
| `list_source_empty`, `workbench_*`, `input_not_given`, `input_unknown`, `files_unused`, `edit_fields_invalid`, `if_old_format`, `condition_*`, `artifact_invalid`, `code_syntax`, the secret and the observe entries, `mocks_not_published` and the entries about consumers | no | none |

What the check does not carry: the way inside the setting (`key` is the setting of the node, not `outputs[1].value`) and the place in the text (no span). The same text twice in one setting, or in two settings of one node, is one entry (as before: two entries with the same message were already one), so a client matches a reference by the node that holds it and its text, which has one verdict anyway.

The check does **not** say that an agent's answer format no longer has a field the reference reads as a value (`data.removed`). It says `not_a_list` only when the reference reads the length of such a field (`data.removed.length`). The client's own `data_field_missing` has no counterpart on the server.

## 3. Decision

**The API gains one optional field and one query parameter; nothing is removed or renamed.**

- Each entry of the check (`FindingRead`, also in the `409` of publishing) has `reference`: `null`, or `{key, text, source_id, about}`. `key` is the setting (the first one when the text stands in more than one), `text` the reference as written, `source_id` the node it names (an id, or a name only one node has; `null` for a name no node has or more than one has, or a spelling that names none), `about` is `data` or `flow`. The four flow codes (`FLOW_CODES`) are `flow`: the message and the code are as they were, the field only marks them so that a tab for data can leave them out. Old clients that ignore the field keep working.
- `GET .../check?scope=references` (default `all`, which is the check as before) reads only the settings' references and answers the entries that have a `reference`. It does not read the code of the nodes in the sandbox, nor the secrets, wiring and contracts, so it is light enough to ask after a change. It still reads the other actions' node names, because that is what tells a name that is nowhere from a name of another action.

**The Mapping tab asks and merges** (`mapping-server-model.js`, `#askTheCheck` of the editor):

- A moment (300 ms) after the graph changed and only when what the answer depends on changed (the settings of every node, the names, kinds and answer formats), the editor asks `scope=references`. It asks only while the Mapping tab is shown and the graph is the draft. A failed request leaves the tab as it was and the next change asks again. Nothing is stored in the browser.
- The answer is made for the graph as it was when it was asked. A verdict is used only while the settings of the node that holds the reference are unchanged **and** the set of nodes (ids, names, kinds, answer formats) is the same as then. Anything else drops it at once, without waiting for a new answer, so an old answer never marks a reference that was fixed; the tab judges it by itself meanwhile. An answer that arrives after a newer question was asked is dropped.
- Only entries about `data` with a code that the tab has words for are kept: `node_missing`, `reference_unknown_node`, `name_ambiguous`, `reference_malformed` (the reference is *broken*, marked at the node that holds it) and `node_no_result`, `node_no_files`, `not_a_list` (the line *does not fit*). The other data entries (`output_missing`, `file_not_handed`, `placement_no_contract`, and the ones that are not about nodes) and every flow entry are ignored.
- **The server's word wins where both judge a reference.** A reference the editor calls broken is dropped when the server says the node is there and the value is not. Where the editor already says *does not fit* its own verdict stays, because it has better words (a field the answer format lost against "not a list"). The editor keeps judging what the server does not say: before the first answer, without a network, and the things the check does not look at (`data_field_missing`, `type_conflict`).
- **A name no node has** (`${(Nobody).x}`) is marked when, and only when, the server says `node_missing` for it: the name exists in no action. A name of another action is `node_elsewhere`, a flow entry, and is not marked. The words for it (`broken.node_missing_named`: *No node is called Nobody, in this action or in another one.*) are new, in English and German; the looks are those of ADR-162.

## 4. Consequences

- The tab marks one case more than before (a name that is nowhere) and can mark a value the editor cannot judge (a list read from a Code node's data, a file of a Workbench node) when the server does.
- **`AGENT_OWN_DATA` and the shared-name check stay.** The server does not say `data_field_missing`, so the mirror of the reserved names cannot go; adding that entry to the check would add errors to graphs that publish today and change what the user has to acknowledge, which is a decision of its own. The editor's own `name_ambiguous` and `reference_unknown_node` stay too, because the tab must work before the first answer and without the check. The drift risk is therefore as before, and now named in one place.
- A mapping that the editor writes goes to the draft first and the check reads the draft, so the answer follows a change by a moment; in between the tab uses its own verdict.
- The check for references reads the node names of all other actions on each question. That is a query per graph; for a very large installation a cache of the names would be a next step.
- Not built: the words for `output_missing`, `file_not_handed` and `placement_no_contract` (a placement's outputs), a path or a span in `reference`, and a `data_field_missing` entry of the check.

## Update (2026-12-09): the words for a placement's outputs are built

[ADR-169](169-the-mapping-tab-in-the-pipeline-editor.md) builds two of the items under "Not built" in section 4: the words for `output_missing` and `placement_no_contract`. Both codes are in `UNFIT_CODES` of `mapping-server-model.js` with words in English and German (`verdictWords` in `mapping-details.js`); the editor also says `output_missing` itself, from the contract it has read of the definition a placement runs, and the check's word wins where it has answered. The list under "Not built" is now: the words for `file_not_handed`, a path or a span in `reference`, and a `data_field_missing` entry of the check. The server changed nothing for this: the two entries and `?scope=references` for a pipeline existed, and tests for a pipeline were added.
