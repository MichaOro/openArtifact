# ADR-153: A setting may depend on two settings, "not set" is a value of a condition, and an effect may fall back to a second setting

**Status:** Accepted  
**Date:** 2026-12-08  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-054](054-node-kinds-as-yaml-manifests.md) (the manifest gets `and` in `shown_when`, `null` in its values and `when_unset` in `effect`), [ADR-086](086-dry-run.md) (the effect of a kind may be decided by a second setting)  
**Amended by:** —  
**Implemented in:** `openartifact/graph/manifest.py` (`ShownCondition`, `ShownWhen`, `EffectFallback`, `EffectSpec.when_unset`, the check that a condition names settings of the kind), `graph/effects.py` (`effect_of`), `graph/node_types.py` (`NodeType.value_of`), `static/js/editor/settings-plan.js` (`isShown`, `dependsOn`), `settings-layout.js`, `tools/node_reference.py` (`_clause`, `_shown_when`), `tests/test_manifest_models.py`, `tests/test_effects.py`, `tests/test_graph_added_setting.py` (what happens to the mark when a kind gains a setting), `tests/test_node_reference.py`, `tests/js/settings-plan.test.mjs`; no node kind uses them yet, no migration, no route  
**Affected chapters:** —

## 1. Context

The manifest of a node kind can say that a setting is drawn only while one other setting has one of some values (`shown_when`), that the options of a select follow another select (`options_by`), and
that the effect of a kind on the world outside the run, which the dry run needs, is decided by one setting (`effect.setting`). A kind that wants a third level of choice (an operator, then a resource, then the
settings of that pair) cannot say "this setting is for Update **and** Body" with one condition. A kind that is changed from one shape of settings to another cannot tell the two apart, because every
node holds the default of every setting.

This step builds the small, generic parts that a kind with two shapes needs. It changes no node: no manifest uses any of them yet, and no stored configuration, golden or description of a kind is different.

## 2. Decision

**A list of more conditions.** `shown_when` may carry `and`, a list of `{setting, values}` of the same kind. The setting is drawn when its own condition and every condition of the list hold. An empty `and`, an entry
without values and an entry with an `and` of its own are refused when the manifest is read. Nothing on the server evaluates the condition (the editor does); the server checks only the manifest.

**"Not set" as a value.** A value of `shown_when.values` may be `null`: it holds when the other setting has no value and no default. The editor already reads such a setting as `null`; an empty text is a value, not "not set".

**The conditions name settings of the kind.** The manifest of a kind is refused when a `shown_when` (or an entry of its `and`) names a setting the kind does not have. Every manifest that ships passes the check.

**A second setting for the effect.** `effect.when_unset` is `{setting, reading}`: where the first setting has no value and no default, the second decides the same way (its stored value, else its default; a value in
`reading` reads, anything else, or no value, writes). A first setting with a value decides as before and the second is never asked. It needs `setting` and must name another setting. A kind whose first setting has
a default never reaches the second; the shape with two ways to say what the node does gives the first one no default.

**What the mark does when a kind gains a setting (verified, not changed).** A draft is read with the default of every setting filled in and a published version stored the defaults of its day, so a setting a kind
gains later is in the draft and not in the published version: every draft that holds a node of the kind shows as "changed since publication" until it is published again (`graph/versions.py` `fingerprint`).
A test adds a setting to a kind that has a published action and shows it, with a default of `null` and with another default, and that publishing again clears the mark. Nothing avoids it: it is how every
setting added so far behaved, a run is not affected, and the user sees which drafts an update touched. `NodeType.value_of(config, key)` reads a setting of a config that was stored before the setting existed
(the value it holds, else the default of the manifest).

## 3. Consequences

- A later step can offer a third level of choice in one kind and keep the nodes it already has exactly as they are. The conditions that are possible stay the conjunction of "one of these values" lists; an "or" of two
  settings is not built.
- The node reference tool writes the new conditions in words ("Shown only when Operator is `Get` and Resource is `Body`", "... is not set"); a condition with one setting reads as it did, so no page changes.
- Not built: an "or" between settings, a condition on a value of another kind of node, and any change of the editor's choice of the first option when a select has no value.
