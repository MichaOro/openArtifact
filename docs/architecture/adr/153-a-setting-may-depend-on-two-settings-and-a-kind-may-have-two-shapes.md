# ADR-153: A setting may depend on two settings, "not set" is a value of a condition, an effect may fall back to a second setting, and a setting added later does not mark the drafts

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-054](054-node-kinds-as-yaml-manifests.md) (the manifest gets `and` in `shown_when`, `null` in its values, `when_unset` in `effect` and `omit_unset` in a setting), [ADR-070](070-versions-of-actions-and-pipelines.md) (what the mark "changed since publication" compares for a setting that a kind gained), [ADR-086](086-dry-run.md) (the effect of a kind may be decided by a second setting)  
**Amended by:** —  
**Implemented in:** `openartifact/graph/manifest.py` (`ShownCondition`, `ShownWhen`, `EffectFallback`, `EffectSpec.when_unset`, `SettingSpec.omit_unset`, the check that a condition names settings of the kind), `graph/effects.py` (`effect_of`), `graph/node_types.py` (`Setting.omit_unset`, `NodeType.effective_config`, `NodeType.value_of`), `static/js/editor/settings-plan.js` (`isShown`, `dependsOn`), `settings-layout.js`, `tools/node_reference.py` (`_clause`, `_shown_when`), `tests/test_manifest_models.py`, `tests/test_effects.py`, `tests/test_graph_added_setting.py`, `tests/test_node_reference.py`, `tests/js/settings-plan.test.mjs`; no node kind uses them yet, no migration, no route  
**Affected chapters:** —

## 1. Context

The manifest of a node kind can say that a setting is drawn only while one other setting has one of some values (`shown_when`), that the options of a select follow another select (`options_by`), and
that the effect of a kind on the world outside the run, which the dry run needs, is decided by one setting (`effect.setting`). A kind that wants a third level of choice (an operator, then a resource, then the
settings of that pair) cannot say "this setting is for Update **and** Body" with one condition. A kind that is changed from one shape of settings to another cannot tell the two apart, because every
node holds the default of every setting. And a setting added to a kind that already has nodes makes every draft that holds such a node show "changed since publication", because the draft is read with the
defaults filled in (`NodeType.effective_config`) and a published version stored the defaults of its day: a new key with a default is in the draft and not in the version, although nothing that runs is different.

This step builds the small, generic parts that a kind with two shapes needs. It changes no node: no manifest uses any of them yet, and no stored configuration, golden or description of a kind is different.

## 2. Decision

**A list of more conditions.** `shown_when` may carry `and`, a list of `{setting, values}` of the same kind. The setting is drawn when its own condition and every condition of the list hold. An empty `and`, an entry
without values and an entry with an `and` of its own are refused when the manifest is read. Nothing on the server evaluates the condition (the editor does); the server checks only the manifest.

**"Not set" as a value.** A value of `shown_when.values` may be `null`: it holds when the other setting has no value and no default. The editor already reads such a setting as `null`; an empty text is a value, not "not set".

**The conditions name settings of the kind.** The manifest of a kind is refused when a `shown_when` (or an entry of its `and`) names a setting the kind does not have. Every manifest that ships passes the check.

**A second setting for the effect.** `effect.when_unset` is `{setting, reading}`: where the first setting has no value and no default, the second decides the same way (its stored value, else its default; a value in
`reading` reads, anything else, or no value, writes). A first setting with a value decides as before and the second is never asked. It needs `setting` and must name another setting. A kind whose first setting has
a default never reaches the second; the shape with two ways to say what the node does gives the first one no default.

**A setting that is left out of the effective config while it is unset.** A setting stored in `config` may say `omit_unset: true`. `effective_config` then leaves it out while the node holds no value for it, so a draft
is the same as the published version in that key and the mark stays off. The code that reads such a setting takes its default through `NodeType.value_of(config, key)`; the editor needs nothing, it shows the default of
a setting that is not stored. A value that is set is a change like any other, and sending `null` resets the key (it is no longer stored). The flag is not part of the description the editor gets, and it is
only for settings a kind **gains**: a setting that a published version already holds with its default is in the draft too, and the flag would make the two differ.

**The mark, measured.** A test adds a setting with a default of `null` to a kind that has a published action (what an update does): without the flag the draft of that action is "changed since publication"; with the
flag it is not, becomes changed when the node stores a value and is not changed again when the value is cleared. For the stored data of one installation this means: before an update that adds settings with the flag,
nothing; without the flag, every draft that holds a node of that kind.

## 3. Consequences

- A later step can offer a third level of choice in one kind and keep the nodes it already has exactly as they are. The conditions that are possible stay the conjunction of "one of these values" lists; an "or" of two
  settings is not built.
- The node reference tool writes the new conditions in words ("Shown only when Operator is `Get` and Resource is `Body`", "... is not set"); a condition with one setting reads as it did, so no page changes.
- A setting with `omit_unset` is not in the config a run reads when it is not stored: the code of the kind must use `value_of`. A published version does not freeze such a default, so a later change of the default changes
  what an older version does for a node that never stored the value; use the flag only where the code treats "not stored" as its own state.
- Not built: an "or" between settings, a condition on a value of another kind of node, and any change of the editor's choice of the first option when a select has no value.
