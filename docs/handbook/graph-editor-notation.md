---
id: graph-editor-notation
title: The text notation
summary: How the handbook writes a drawing as lines of Node.port -> Node.port, how to read such a line on the canvas and how to draw it, with an example action that is built from the notation and run.
order: 660
since: 0.1.0
tags: [graph editor, notation, text notation, Node.port, ports, connections, examples]
---

# The text notation

A drawing is a picture, and the handbook has no pictures. It writes a drawing as **one line per connection**:

```text
Source.output_port -> Target.input_port
```

The line says: draw a connection from the output port `output_port` of the node `Source` to the input port `input_port` of the node `Target`. Both names are written as the card shows them. A port is written by its stored name (`pass`, `in`, `not_pass`), not by its label (**On Pass**, **Input**, **Not pass**); the table of ports is in [Connections and ports](graph-editor-connections.md). The names of the fixed nodes are `Trigger`, `Output` (action editor) and `Complete` (pipeline editor). The port is what stands after the last dot, so a node name may contain dots.

The order of the lines is not the order of the run; the order of the run is given by the arrows.

## From a line to the canvas

To draw `Check.pass -> Yes.in`:

1. Add the nodes with **+** and give them the names the notation uses (menu **Rename**, or **F2**).
2. Press on the port **Pass** of `Check` (an output, at the right edge of the card).
3. Drag to the port **Input** of `Yes` (an input, at the left edge). It lights up. Let go.

You may start at the input and drag to the output; the connection is the same. To read a canvas as notation, take every line and write it down from its output to its input.

| On the canvas | In the notation |
|---------------|-----------------|
| The line from the Trigger to the first node | `Trigger.out -> Say.in` |
| A node leaves by its normal exit | `Say.pass -> Output.pass` |
| The two exits of an If node | `Check.pass -> Yes.in` and `Check.not_pass -> No.in` |
| The failure exit of a node (setting **If the node fails**: **Error output**) | `Fetch.fail -> Handle.in` |
| Two exits into one input (an input may take several lines) | `Yes.pass -> Output.pass` and `No.pass -> Output.pass` |
| A tool hanging below an agent | `Search.tool -> Helper.tools` |
| The branch of a loop and the way back | `Each.each -> Work.in` and `Work.pass -> Each.next` |
| A stage in a pipeline | `Trigger.out -> Build.start`, then `Build.start -> Compile.in` (to its first action), `Compile.pass -> Build.end`, `Build.end -> Complete.in` |

## An example: one node

This action has a node `Say` (an **Edit Fields** node) between the Trigger and the Output:

```text example=canvas-chain
Trigger.out -> Say.in
Say.pass -> Output.pass
```

In the node **Say** the setting **Fields** holds one line:

```text setting=canvas-chain.Say.fields
hello = from the canvas
```

The step of **Say** shows:

```text expected=canvas-chain step=Say
{"hello":"from the canvas"}
```

## An example: two exits

An **If** node has two normal exits, **Pass** and **Not pass**. Both branches lead to the same input of the Output, which is allowed because an input may take several lines:

```text example=canvas-branch
Trigger.out -> Check.in
Check.pass -> Yes.in
Check.not_pass -> No.in
Yes.pass -> Output.pass
No.pass -> Output.pass
```

The node **Check** compares `${card.title}` with the text `Urgent` (one condition, operator **equals**). The nodes **Yes** and **No** are **Edit Fields** nodes:

```text setting=canvas-branch.Yes.fields
answer = yes
```

```text setting=canvas-branch.No.fields
answer = no
```

For a card with the title `Item` the condition does not hold, the run leaves **Check** by **Not pass**, and the step **No** shows:

```text expected=canvas-branch step=No
{"answer":"no"}
```

The node **Yes** does not run at all: a node that nothing reaches has no step.

## An example: a stage in a pipeline

A pipeline is written the same way. A stage's **Start** is an input for the line that arrives from before and an output for the lines to its first action:

```text example=canvas-pipeline
Trigger.out -> Build.start
Build.start -> Compile.in
Compile.pass -> Build.end
Build.end -> Complete.in
```

`Build` is the stage and `Compile` is the action in it, named by the action definition that it runs. The connection `Compile.pass -> Build.end` is the one that closes the stage.

## Mistakes

- **A port written by its label.** `Check.Pass -> Yes.Input` names no port; write `Check.pass -> Yes.in`.
- **An exit that is not there.** `Fetch.fail` needs **If the node fails** set to **Error output** first; otherwise the editor refuses with "The error output of 'Fetch' is off: set 'If the node fails' to 'Error output' first".
- **The same output twice.** An output has one connection; the second line of `Say.pass -> A.in` and `Say.pass -> B.in` replaces the first. Use an If or a Switch to branch.
- **Two nodes with the same name.** A line then names two nodes. Give every node its own name.
