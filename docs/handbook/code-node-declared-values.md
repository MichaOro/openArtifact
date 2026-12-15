---
id: code-node-declared-values
title: Declared values and files of the Code node
summary: How to name the values a Code node takes in and the values and files it promises to hand back, so that you can draw them in the Mapping tab and a missing one fails with its name.
order: 21
since: 0.8.0
tags: [code, python, values, files, mapping, input values, output values, output files]
---

# Declared values and files of the Code node

The [Code node](code-node.md) reads the run through `context` and hands back `result`. That works without any setting. When you want to **draw** what goes in and out in the Mapping tab, or want the node to fail when its code forgets a value, declare them in three optional settings of the node.

| Setting | Declares | The code uses it as |
|---------|----------|---------------------|
| **Input values** | A name, a type and a value: a text with references such as `${(Names).data.names}` or `${card.title}`. | `context["values"]["name"]` |
| **Output values** | A name, a type and whether it is required (it is, until you untick it). | `result["data"]["name"]` |
| **Output files** | One file path a line. A `?` at the end (`notes.txt?`) makes a file optional. | `result["files"]` |

The application works out each input value before the code runs and gives it the declared type: a number is a number, a list of texts is a list. A value that does not fit its type fails the node with the name and the value, and the code does not start. Each value may be as long as any text of the application (100,000 characters). `context["inputs"]` stays what it was: the inputs of the action.

## A worked example

Two Code nodes: **Names** returns a list in `data` (the script of the section on data in the Code node page), **Counter** takes it in. Settings of **Counter**:

- **Input values**: `names`, type List of texts, value `${(Names).data.names}`; `title`, type Text, value `${card.title}`.
- **Output values**: `count`, type Number.
- **Output files**: `report.md`.

```python example=declared
names = context["values"]["names"]
title = context["values"]["title"]
result = {
    "output": f"{title}: " + ", ".join(names),
    "data": {"count": len(names)},
    "files": [{"path": "report.md", "content": f"{title}: {len(names)} names\n"}],
}
```

```json context=declared
{"values": {"names": ["Ada", "Grace", "Linus"], "title": "Team"}}
```

The step shows:

```text expected=declared
Team: Ada, Grace, Linus
```

```json expected-data=declared
{"count": 3}
```

```text expected-file=declared path=report.md
Team: 3 names
```

A later node reads the declared value as `${(Counter).data.count}` (here `3`) and the file as `${node:Counter.file:report.md}`. In the **Mapping** tab the declared names are anchors: draw a line from `count` of Counter to a setting of the next node, or from `data.names` of Names to the value `names`, and the editor writes those references for you. A reference you type is drawn as the same line.

## When the code does not keep its promise

A required output value that the code did not set in `result["data"]` fails the node:

```python example=err-declared app
result = {"data": {"total": 3}}
```

```text expected-error=err-declared
Output value "count" is declared but the code did not set it in result["data"]
```

A value of the wrong type fails with its name and what the code set (`Output value "count" does not fit its type (number): the code set "3"`), and a required file that the code did not return fails with `Output file "report.md" is declared but the code did not return it in result["files"]`. A value that is not required and not set is empty.

## What stays as it was

Nothing is read from your code: a value exists for the editor only when you declare it. Keys of `data` and files that you do not declare keep working, and a node with no declaration behaves as before. Once a node declares output values, the Mapping tab marks a reference to a key it does not declare as not fitting, because a renamed or removed value is the usual reason. The key still works at run time when the code sets it. The limit of `data` is the one of the [Code node](code-node.md), and the names of output values are lowercase letters, digits and `_`.
