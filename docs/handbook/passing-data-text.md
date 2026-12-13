---
id: passing-data-text
title: Output text and data
summary: How the text and the JSON data of a node reach the next node, what a path reads, how an object differs from the text of an object, how to turn text into a typed value again, and what a Code node sees.
order: 1510
since: 0.1.0
tags: [output, data, json, objects, lists, types, code node]
---

# Output text and data

Every node that runs leaves two things in the run: its **output**, a text, and its **data**, JSON values. Which node leaves which is on the page of the node; a Code node chooses both with `result` ([The Code node](code-node.md)).

## Data

Build `Trigger -> Make -> Use -> Peek -> Output`. **Make** is a Code node that hands over text and data, **Use** an Edit Fields node that reads them, **Peek** a Code node that looks at the types:

```python example=make app
result = {
    "output": "2 names",
    "data": {"names": ["Ada", "Grace"], "count": 2, "owner": {"name": "Ann"}},
}
```

```python example=look app
data = context["nodes"]["Make"]["data"]
print("data count", type(data["count"]).__name__)
print("data names", type(data["names"]).__name__)
print("var owner", type(context["vars"]["owner"]).__name__)
print("var count", type(context["vars"]["count"]).__name__)
```

```text example=data-run
Trigger.out -> Make.in
Make.pass -> Use.in
Use.pass -> Peek.in
Peek.pass -> Output.pass
```

```text setting=data-run.Use.fields
text = ${node:Make.output}
count = ${node:Make.data.count}
first = ${node:Make.data.names.0}
all = ${node:Make.data}
owner: json = ${node:Make.data.owner}
```

```text expected=data-run step=Use
{"text":"2 names","count":"2","first":"Ada","all":"{\"names\":[\"Ada\",\"Grace\"],\"count\":2,\"owner\":{\"name\":\"Ann\"},\"files\":[]}","owner":{"name":"Ann"}}
```

- `output` is the text. `data.count` is a number in the data, but a reference gives text, so the row `count` holds the text `2`.
- `data.names.0` is the first item of a list, `data` alone the whole object as compact JSON text. A Code node adds the key `files` to its data, the list of the files it returned (empty here).
- `owner: json = ...` is a row with the type `json`: the reference gives the compact JSON text, the row reads it again as an object. The variable `owner` is an object and `${var.owner.name}` reads into it.

**Peek** shows what a script sees of the same values:

```text expected=data-run step=Peek
data count int
data names list
var owner dict
var count str
```

The rule: **data keeps its types for a script, a reference always makes text**. Give a row a type (`number`, `boolean`, `json`) where a later node must have the typed value ([Variables](expressions-variables.md)).

## Output text

The output is what the node says: a Code node's printed text, the answer of an HTTP node, the comment text an Artifact node wrote. Use it where you want the text itself. Mind three things:

- A reference to `output` is the **whole** text, short or long (up to what the step keeps, the size of a value kept whole: 960 Ki characters by default). That holds for an agent with an answer format whose field went to a file, too: the output shows the field with its text. Only the stored context of the run and the `context.json` a Code node reads show the first 4 KiB with `[output truncated]`.
- A node that only hands numbers or lists on has little output; read its `data`.
- A text that looks like JSON is still text. `${node:Fetch.output.user}` is not a path ([The syntax of a reference](expressions-syntax.md)); turn the text into an object with a Code node (`json.loads`) and hand it on as `data`, or with a `json` row.

## Data that is too large or in the wrong place

`data` of a Code node may be 1048576 characters (1 Mi) as JSON. More fails the node, see [Sizes and limits of data](passing-data-limits.md). An HTTP node does not store the parsed body as data: the body is its output.

## Related pages

[Files](passing-data-files.md), [Variables and references](variables-and-references.md), [Lists and loops](lists-and-loops.md) for lists made by Split List.
