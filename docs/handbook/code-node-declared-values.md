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
| **Output values** | A name, a type, whether it is required (it is, until you untick it) and, if you like, the variable of your code it is read from. | `result["data"]["name"]`, or a variable |
| **Output files** | A row for each file: the file (its path), the name a later node reads it under (empty: the path) and whether it is required (it is, until you untick it). | `result["files"]` |

The application works out each input value before the code runs and gives it the declared type: a number is a number, a list of texts is a list. A value that does not fit its type fails the node with the name and the value, and the code does not start.

A list of objects, such as the `files` of a Workbench List or the entries of a Split List, is a value of the type **List or object**. Give it the reference `${(List).data.files}` and the code reads `context["values"]["files"]` as a list of dicts, for example `[f["path"] for f in files if "report" in f["path"]]`. An entry is a text, a number, true, false, an object or a list, never null: a null entry fails the node with `entry 3 is null`. A text that begins with `[` or `{` is read as JSON; any other text is one text per line, as for a list of texts. **List of texts** stays strict: it refuses an entry that is not a text. The same type is offered for an output value, so the code can hand back a list of objects in `data`. Each value may be as long as any text of the application (100,000 characters). `context["inputs"]` stays what it was: the inputs of the action.

## A worked example

Two Code nodes: **Names** returns a list in `data` (the script of the section on data in the Code node page), **Counter** takes it in. Settings of **Counter**:

- **Input values**: `names`, type List of texts, value `${(Names).data.names}`; `title`, type Text, value `${card.title}`.
- **Output values**: `count`, type Number.
- **Output files**: one row, file `report.md`.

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

## A value from a variable of the code

A script often has the value in a variable already. Give the row of the output value a **Variable in the code** next to its **Name in the mapping**, and you need not put the value into `result` yourself. After the run the application reads that top-level variable of your script and puts it into `data` under the name. The variable and the name may be the same: a row with only one of the two works, and its name is the variable (which must then be a valid name).

```python example=variable app
previous = 4
iteration = previous + 1
```

With the row `iteration` -> `it_count` (type Number), the step shows:

```json expected-data=variable
{"it_count": 5}
```

A later node reads it as `${(Counter).data.it_count}`. You can still set `result["data"]` yourself, and the two work together: if the code sets `result["data"]["it_count"]` too, that entry wins over the variable. Only a variable of the top level of the script is read (not one inside a function), and only the ones you name; the value must be plain data: text, a number, true or false, nothing, a list or an object with text keys. Anything else (a set, a function, a date) fails the node with the variable and its type.

## When the code does not keep its promise

A required output value that the code did not set in `result["data"]` fails the node:

```python example=err-declared app
result = {"data": {"total": 3}}
```

```text expected-error=err-declared
Output value "count" is declared but the code did not set it in result["data"]
```

A required row with a variable fails when the code sets neither: `Output value "it_count": the code sets neither the variable "iteration" nor result["data"]["it_count"]`. A value of the wrong type fails with its name and what the code set (`Output value "count" does not fit its type (number): the code set "3"`), and a required file that the code did not return fails with `Output file "report.md" is declared but the code did not return it in result["files"]`. A value that is not required and not set is empty.

## Another name for a file

The name of an output file is the name under which the file is kept in the run. A row with the file `out/raw.md` and the name `report.md` is read by a later node as `${node:Counter.file:report.md}`; the file is no longer there under `out/raw.md`. The code still returns it under its path in `result["files"]`. Two files may not end up with one name: that fails the node and says so. The older form of the setting, one path a line with a `?` for an optional file, is still read as rows.

## Input files as rows

The setting **Input files** is the same list of lines as before, shown as rows **Name** and **Value**: the name is the name the file has in your code (`in/NAME`), the value is the reference such as `${node:Fetch.file:report.md}`, which you can also draw in the Mapping tab. A row with no name keeps the path the file has in the node that made it. What is stored is the text `name = ${...}`, so no node needs a change.

## What stays as it was

Nothing is read from your code: a value exists for the editor only when you declare it. Keys of `data` and files that you do not declare keep working, and a node with no declaration behaves as before. Once a node declares output values, the Mapping tab marks a reference to a key it does not declare as not fitting, because a renamed or removed value is the usual reason. The key still works at run time when the code sets it. The limit of `data` is the one of the [Code node](code-node.md), and the names of values are letters of either case, digits and `_`, starting with a letter or `_` (`itCount` and `itcount` are two names).
