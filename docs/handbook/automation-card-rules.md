---
id: automation-card-rules
title: Card rules
summary: The rules of a lane and of the board, which conditions they test, which actions they have (mark, colour, format, status, labels, move, archive, delete, notify), when each one is applied, the safeguards and the messages.
order: 1660
since: 0.1.0
tags: [rules, lane, board, card rules, archive, delete, move, label, colour, notify, sweeper]
---

# Card rules

A **card rule** says: **when** a condition holds for a card, **then** do something with it. Rules work on cards only. They colour, mark, format, set the status and labels, move, archive, and delete archived cards. They never start a pipeline: see [Starting a pipeline](pipelines-starting.md) for what does.

There are two kinds of place for rules:

- The rules of a **lane** work on the cards of that lane. Open the menu of the lane and choose **Settings**; the window **Lane settings** opens on its rules.
- The rules of the **board** work on every card. Open the board options menu and choose **Settings**; the window **Board settings** has the area **Rules**.

A rule has an optional **name** (at most 80 characters), a switch, a **when** and one to six **then** actions. A place holds at most 20 rules. The **when** is either **Always** ("every card in this lane" or "every card on the board") or **Only when...** a condition, built in the rule builder as for a [guard](guards-conditions.md): tests in groups, **All of these (AND)** or **Any of these (OR)**, four levels deep and at most 50 tests. A rule that is off holds for nothing and says nothing. A rule with no name is called by its place in the list ("Rule 2").

## The conditions

| Field | Key | Operators | Value |
|-------|-----|-----------|-------|
| Lane (board rules only) | `lane` | is, is not | the lane, by its id; the editor offers titles |
| Status | `state` | is, is not | one or more of your status values |
| Label | `label` | has, does not have | one or more of your labels |
| Time in the lane | `in_lane` | is at least, is below | a time, 0 to 3,650 days |
| Time since the last activity | `idle` | is at least, is below | a time |
| Age of the card | `age` | is at least, is below | a time |
| Time since archived | `archived_for` | is at least, is below | a time |
| Title | `title` | is, is not, contains | text, 1 to 120 characters |
| Text | `body` | contains | text, 1 to 120 characters |
| Has a parent | `has_parent` | is, is not | Yes or No |
| Phase of the lane | `phase` | is, is not | Backlog, In progress, Done |
| Artifact field | `field.NAME` | is, is not, contains | text |

Time in the lane counts from the last time the card **came into** the lane (a move, its creation, taking it out of the archive). The last activity is any change of the card, a comment, or a move; archiving is not a sign of life. Text is compared without regard to case. The **phase of the lane** is what the lane means, not a mark on the card (see **Lane meaning** below).

## The actions

| Action | Shown as | Lane | Board | What it does |
|--------|----------|------|-------|--------------|
| `label` | **Add a mark** | yes | yes | Draws a chip with a text (1 to 24 characters) in a tone on the card: green, red, yellow, blue or grey. |
| `unmark` | **Remove a mark** | yes | yes | Hides every mark with that text while the condition holds. |
| `colour` | **Colour the card** | yes | yes | Tints (**Fill**) or frames (**Border**) the card in a tone or a custom colour (`#RGB` or `#RRGGBB`). |
| `format` | **Format the card** | yes | yes | Sets bold, italic, strikethrough and underline, and a text colour, for the title and for the body. |
| `phase` | **Lane meaning** | yes | no | Says the lane means Backlog, In progress or Done. A card in a lane that means Done counts as done for its parent. |
| `set_state` | **Set the state** | yes | no | A card that enters the lane gets this status. |
| `labels` | **Labels** | yes | no | A card that enters the lane gets labels added or removed; "All other labels" can be kept or removed. |
| `move` | **Move card to lane** | yes | yes | Moves the card to a lane. |
| `archive` | **Hide the card (archive it)** | yes | yes | Archives the card. |
| `delete` | **Delete the archived card** | no | yes | Deletes an archived card for good. |
| `notify` | **Notify** | yes | yes | Shows a short box that the rule was executed. |
| `set_done` | **Set card as done** | old rules only | no | The older way to mark cards as finished. It is still read; a new rule uses **Lane meaning**. |

A rule may have **Add a mark** and **Remove a mark** several times. Each other action may appear **once** in a rule: `a rule can have the action colour only once (two of them would contradict each other)`.

## When a rule is applied

| Kind | When |
|------|------|
| Marks, colour, format, done | Whenever a card is read. Nothing is stored, so they follow the facts of the moment: a rule on "Time in the lane" changes the card as time passes. |
| `set_state`, `labels` | Once, when a card **enters** the lane. The change is stored. |
| `move` | After every saved change of a card (a label, the status, a lane entered, taking it out of the archive), and never for cards that are already there. |
| `archive`, `delete` | By a **sweeper** every 15 minutes (the operator can change this, `OPENARTIFACT_CARD_SWEEP_INTERVAL_SECONDS`, or set 0 for "only when saved") and when you save the rules. |

When several rules speak of one card, labels and marks add up (the same one once), **the first rule that colours wins** (the rules of the card's lane before those of the board, each in the order of its list), a mark that **Remove a mark** names is not drawn whatever the order, and a card is hidden or done when any rule says so.

## Examples

**Move a card to another lane.** On the lane **Backlog**: when the label **bug** is on a card, move it to **In Progress** and say so. In the rule builder this is: **Only when...** Label has bug; then **Move card to lane** In Progress and **Notify**. As it is stored:

```json rule=move-bugs
{
  "name": "Bugs go on",
  "when": {"type": "group", "mode": "all", "items": [{"type": "condition", "field": "label", "op": "has", "value": ["LABEL-ID"]}]},
  "actions": [{"action": "move", "params": {"lane_id": "LANE-ID"}}, {"action": "notify", "params": {}}]
}
```

A card that gets the label **bug** (or is made with it) leaves the lane at once. A card without it stays.

**Mark and frame.** On the board: when the title contains "Fine", add the mark **Hot** in red and frame the card in red:

```json rule=mark-hot
{
  "when": {"type": "group", "mode": "all", "items": [{"type": "condition", "field": "title", "op": "contains", "value": "Fine"}]},
  "actions": [{"action": "label", "params": {"text": "Hot", "tone": "red"}}, {"action": "colour", "params": {"tone": "red", "mode": "border"}}]
}
```

**Archive what stays too long.** On a lane: **Hide the card (archive it)** when **Time in the lane** is at least 14 days. The sweeper archives such a card, and saving the rules archives them at once.

## Move, and the loop guard

A rule that moves cards can move one card in circles. Two safeguards:

- **In one chain** of moves a card is never moved into a lane it has been in already. The history says `did not move the card to LANE: it was in that lane already in this chain of moves`.
- **Over chains**: five moves of one card by rules within 30 seconds, with no person between them, are a loop. The rules that made the moves are **switched off**, and the rule list says `Off: the loop guard switched it off because rules moved one card five times within 30 seconds. Check the rules, then switch it on again.` A person is you in the browser or the assistant; a script through the interface is not one.

A move is skipped, and the history of the card says so, when a run is working on the card (`did not move the card to LANE: a run is working on it`) or when the card is archived (`...: it is archived`). If the target lane is gone, the rule does nothing: "The lane of this rule is not there any more: the rule does nothing." The first matching rule moves the card, lane rules before board rules.

## Delete, and its safeguards

**Delete the archived card** is for the board only and works on **archived** cards only. It starts **switched off** and needs a condition: `A rule that deletes needs at least one condition.` It never deletes a card that has child cards or a run that is working on it; the preview says why ("it has child cards", "it is being processed"). Saving rules that delete asks twice: "These rules delete 3 archived cards for good. Press the button again to confirm." The list **What the rules deleted** keeps the last 100 cards a rule deleted: number, title, lane, rule and time.

## Notify

Since 0.6.0 a rule with **Notify** shows a green box `Rule "NAME" was executed` once for each card it was executed on (an unnamed rule: `Rule 2 was executed`). A click on the box opens the card. The box does not say what the rule did. A rule is executed at the moment one of these is done to a card: archive, delete, move, set the state, set labels. A rule with only marks is never executed, so Notify is refused: `Notify needs another action that is carried out on a card: hide it, delete it, move it, set its state or labels (marks are only drawn, a rule with only marks is never executed)`.

## Preview

The rule window says how many cards match now: "3 cards match now." **Preview now** shows a sample card as the rule draws it. For the sweeper: "A pass now would archive 2 and delete 1 cards; 1 are spared."

## Messages

| Message | Cause | Cure |
|---------|-------|------|
| `A rule asks for a label that does not exist.` | The label was deleted or never made. | Define it in the board settings first. |
| `A rule sets a state that does not exist.` | The status value was deleted. | Choose another. |
| `delete: give at least one condition (an empty rule would hit every archived card)` | **Delete** with **Always**. | Add a condition. |
| `“Only when…” needs at least one condition. Name one, or choose “Always”.` | **Only when...** with nothing in it. | Name a test, or choose **Always**. |
| `a rule has 1 to 6 actions, not 7` | Too many actions. | Use fewer, or two rules. |
| `age: the operator 'contains' does not fit; use at_least, below` | The operator does not fit the field. | Use one of those named. |
| `in_lane: give seconds` | A time given as something else. | Give a time. |
| `title: give a text of 1 to 120 characters` | An empty text. | Give a text. |
| `This rule has no effect: add or remove a label, or remove all the other labels.` | A **Labels** action that changes nothing. | Choose a label. |

Related: [Board and cards](board-and-cards.md), [Retention rules](automation-retention.md), [Notifications and limits](automation-notifications.md).
