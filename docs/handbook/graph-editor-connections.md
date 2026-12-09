---
id: graph-editor-connections
title: Connections and ports
summary: How to draw, replace, restyle and remove a connection between ports, the kinds of line (flow, failure, tool, loop), the ports of the nodes and the connections the editor refuses, with the messages.
order: 630
since: 0.1.0
tags: [graph editor, connections, ports, edges, on pass, on fail, not pass, tools, loop, refused connection]
---

# Connections and ports

A **connection** says in which order nodes run: when a node is done, the run goes on at the node its output port is connected to. A connection always runs from an **output** port to an **input** port. The editor stores it from the output to the input, whichever end you started from.

## The ports

A port is a dot on the edge of a node card; its label is its tooltip. Inputs are at the left side of a card, outputs at the right side; a tool has its port at the top, an agent has the port for tools at the bottom. In the text notation of this handbook a port is written by its stored name (see [The text notation](graph-editor-notation.md)).

| Node | Inputs (label, stored name) | Outputs (label, stored name) |
|------|----------------------------|-------------------------------|
| Trigger | none | Next `out` |
| Stage | Start `start`, End `end` | First action `start`, Next `end` |
| Action (in a stage) | Input `in` | On Pass `pass`, On Error `error` |
| Pipeline node | Input `in` | Next `out` |
| Complete | Input `in` | none |
| Output (action editor) | On Pass `pass`, On Fail `fail` | none |
| Most execution nodes | Input `in` | On Pass `pass`, On Fail `fail` |
| Timer | Input `in` | Next `out` |
| If | Input `in` | Pass `pass`, Not pass `not_pass`, On Fail `fail` |
| Switch | Input `in` | One output per rule, `case_1` to `case_20` (named after the rule), Else `else`, On Fail `fail` |
| For Each | Start `in`, Next item `next` | Each item `each`, Done `done`, On Fail `fail` |
| Repeat | Start `in`, Next round `next` | Run round `round`, Limit reached `limit`, On Fail `fail` |
| Agent | Input `in`, Tools `tools` | On Pass `pass`, On Fail `fail` |
| A tool | none | Tool `tool` |

Some ports are there only on a condition:

- **On Fail** of an execution node (and **On Error** of an action) exists only while the setting **If the node fails** is **Error output**.
- **On Fail** of the Output exists only while its switch **On Fail** is on.
- A **Switch** has one output for each of its rules (`case_1` for the first rule, and so on): the places beyond its rules have no port. **Else** exists only while its fallback is **Else output**, and **On Fail** only while **If the node fails** is **Error output**.

A stage works both ways at its two points. **Start** sits at its left edge: the line from the node before arrives there, and the lines to the first actions of the stage leave from there. **End** sits at its right edge: the lines from the last actions arrive there, and the line to the next stage leaves from there. Each point has three attachment points, so that several lines can arrive or leave side by side.

## Draw a connection

1. Press on a port and keep the button down. A line follows the pointer. Every port that can take the line lights up and grows; the others stay as they are.
2. Let go on a lit port. The connection is made and saved at once.

You can start at an output or at an input; the lit ports are the ones that fit the other end. **Escape** during the drag cancels it. Letting go anywhere else does nothing (see the next section for the empty canvas).

An **output has at most one connection**: drawing a second one from the same output replaces the first (the new line takes the style of the old one). An **input may be fed by several** outputs.

### Let go on empty canvas

Drag at least 12 pixels from a port and let go on empty canvas, or on an empty part of a stage. The **+** menu opens at the pointer, headed `Connects from: Check · Pass`, and offers only the kinds that have a port that fits. Pick one: the node is made where you let go and connected at once. Nothing fitting gives "No node can be connected here." If the line replaced another one, the editor says "Disconnected from 'Note'." If the server refuses the connection, the new node is taken back and nothing else changes.

## Kinds of connection

| Kind | Drawn | Used for |
|------|-------|----------|
| Flow | A line with an arrow at its end | Every output to an input along the run. |
| Failure | The same, dashed and red | A line that leaves an **error** or **fail** port: On Error and On Fail. |
| Tool | Dashed grey, no arrow, from the top of the tool to the bottom of the agent | A tool attached to the **Tools** port of an Agent node. It belongs to the agent: it is copied with it and does not take part in the run order. The agent calls it only when it needs it. |
| Loop | An arrow that leaves to the right, runs below the nodes and comes up into the bottom of the loop node, with the label **repeats** | The end of the branch of For Each or Repeat, led back to its **Next item** or **Next round** port. |

## Restyle and remove a connection

Move the pointer over a line (or click it to select it): a small bar appears on it with two buttons.

- The pencil, **Change line style**, offers **Curved**, **Straight** and **Elbow**. The style is only about the drawing.
- The bin, **Delete connection**, removes the line.

A selected line is also removed with **Delete** or **Backspace**. Removing a connection has no question and no undo. Deleting a node removes its connections too.

## What the editor refuses

The editor lights only the ports that accept the line, so an impossible connection cannot be made by hand. The server applies the same rules for every other way to change a drawing and refuses with these messages (the editor shows the message in the bar at the top of the canvas and reloads the drawing):

| Case | Message |
|------|---------|
| A node of the main line feeds an action | Stages connect to stages; actions are reached from inside a stage |
| Anything but the start of a stage as target of a stage | The end of a stage is fed by its own actions |
| A stage to itself | A stage cannot be connected to itself |
| The start of a stage to anything but its own action | The start of a stage connects to an action inside that stage |
| An action to the end of another stage | An action connects only to the end of its own stage |
| An action to an action of another stage | Actions connect only to actions of their own stage |
| An action to anything else | An action connects to actions or branch nodes of its stage or to the stage end |
| A node of a stage (an If, a Switch or a Timer) to anything outside its stage, or to the start of a stage | A node of a stage connects only to nodes of that stage or to its end |
| A node outside a stage to an If, a Switch or a Timer inside one | A node outside a stage cannot connect into a stage: a stage is entered through its start |
| A node to itself | A script cannot feed itself (the first word is the stored name of the kind) |
| A tool to anything but Tools | A tool attaches to the Tools port of an Agent node |
| Another node to Tools | Only a tool node attaches to Tools |
| From an error output that is off | The error output of 'Check' is off: set 'If the node fails' to 'Error output' first |
| To the On Fail of an Output with the switch off | That action definition has no On Fail |
| From an unused case of a Switch (it has no rule at that place) | Case 3 is unused: add a rule first |
| A port the kind does not have | A trigger has no input 'out' |

The cure is in the message: connect the right ports, switch the port on, or add the rule an output of a Switch belongs to.
