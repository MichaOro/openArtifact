---
id: recipes-json-between-nodes
title: "Recipe: carry one JSON object through several nodes and actions"
summary: Build a JSON object, change it in a Code node, hand it to a second action as text, read single values out of it at the end and see what each step shows.
order: 2330
since: 0.5.0
tags: [recipe, json, edit fields, code, variables, inputs, outputs, data]
---

# Recipe: carry one JSON object through several nodes and actions

## Problem

You have one thing with a structure, an order with a customer and a list of items, and several steps work on it: one builds it, one adds a total, one reads single values out of it for a message. You want it to stay **one object** all the way, not a dozen unrelated texts, and you want to know what each step really holds at each point.

## Wanted result

After one start on the card `Ada Lovelace`:

- the first action leaves the object in the variable `order`, with a total and a status that the Code node added;
- the second action receives it as text, turns it back into an object, and the card gets the comment `Order 1042 for Ada Lovelace: 2 lines, total 39.0, first item A-1`.

## Prerequisites

- A card; its title is the customer's name.
- A runner, because the node **Code** needs one (see [The Code node](code-node.md)). Everything else needs none.
- You know the three modes of Edit Fields ([Edit Fields in three modes](edit-fields.md)) and how a reference reads into an object ([Variables and references](variables-and-references.md)).

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Edit Fields, mode JSON | [Edit Fields in three modes](edit-fields.md) | builds the object |
| Code | [The Code node](code-node.md) | changes the object (adds a total and a status) |
| Edit Fields, mode Mapping | [Edit Fields in three modes](edit-fields.md) | keeps the changed object; reads single values |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the message |

## The pipeline

Two action definitions. **MakeOrder** builds and changes the object and hands it on as its output:

```text example=make
Trigger.out -> Order.in
Order.pass -> Price.in
Price.pass -> Keep.in
Keep.pass -> Output.pass
```

**ReadOrder** takes it as an input, makes an object of it again and reads values:

```text example=read
Trigger.out -> Take.in
Take.pass -> Facts.in
Facts.pass -> Note.in
Note.pass -> Output.pass
```

The pipeline has two stages, **Build** and **Read**:

```text example=order-pipeline
Trigger.out -> Build.start
Build.start -> MakeOrder.in
MakeOrder.pass -> Build.end
Build.end -> Read.start
Read.start -> ReadOrder.in
ReadOrder.pass -> Read.end
Read.end -> Complete.in
```

## Full configuration

Settings that are not named stay at their defaults.

### Definition MakeOrder

**Order** (Edit Fields). **Mode** `JSON`. The field **JSON** holds one object; every key of its top level becomes a variable, here only `order`. The name of the customer is a reference, which is filled in after the JSON has been read:

```text setting=make.Order.mode
json
```

```json setting=make.Order.json
{
  "order": {
    "id": 1042,
    "customer": {"name": "${card.title}", "email": "ada@example.org"},
    "items": [
      {"sku": "A-1", "qty": 2, "price": 9.5},
      {"sku": "B-7", "qty": 1, "price": 20}
    ]
  }
}
```

**Price** (Code). A script reads the object from the variables and returns a changed copy in its `data`:

```python example=price app
order = context["vars"]["order"]
total = sum(item["qty"] * item["price"] for item in order["items"])
order["total"] = round(total, 2)
order["status"] = "priced"
result = {"data": {"order": order}}
```

**Keep** (Edit Fields, mode Mapping). One row of the type **JSON** replaces the variable `order` by the changed object. Without this node the variable would still hold the first version:

```text setting=make.Keep.fields
order: json = ${(Price).data.order}
```

The **Output** has one output, `order`, of the type **Text**. The text is the whole object as compact JSON:

```json setting=make.Output.outputs
[
  {"name": "order", "type": "text", "value": "${var.order}"}
]
```

### Definition ReadOrder

The **Trigger** has one input:

```json setting=read.Trigger.inputs
[
  {"name": "order", "type": "text", "required": true}
]
```

**Take** (Edit Fields, mode Mapping) makes an object of the text again, with the type **JSON**:

```text setting=read.Take.fields
order: json = ${input.order}
```

**Facts** (Edit Fields, mode Mapping) reads single values, each by its path:

```text setting=read.Facts.fields
id = ${var.order.id}
customer = ${var.order.customer.name}
lines = ${var.order.items.length}
total = ${var.order.total}
first = ${var.order.items.0.sku}
```

**Note** (Artifact): resource **Comment**, operation **Add comment**:

```text setting=read.Note.operation
Add comment
```

```text setting=read.Note.text
Order ${var.id} for ${var.customer}: ${var.lines} lines, total ${var.total}, first item ${var.first}
```

### Pipeline

The action of the stage **Read** gets its input from the first action:

```json setting=order-pipeline.ReadOrder.input_values
{"order": "${node:MakeOrder.data.order}"}
```

## Example values

The card is titled `Ada Lovelace`. The prices are 9.5 and 20; two pieces of the first item and one of the second make 39.

## Expected result

**Order** leaves the object in `data` and as a variable. As text of the step:

```text expected=make step=Order
{"order":{"id":1042,"customer":{"name":"Ada Lovelace","email":"ada@example.org"},"items":[{"sku":"A-1","qty":2,"price":9.5},{"sku":"B-7","qty":1,"price":20}]}}
```

**Price** hands back the changed copy in its data (the order now has `total` and `status` at the end):

```json expected-data=make step=Price
{"order": {"id": 1042, "customer": {"name": "Ada Lovelace", "email": "ada@example.org"}, "items": [{"sku": "A-1", "qty": 2, "price": 9.5}, {"sku": "B-7", "qty": 1, "price": 20}], "total": 39.0, "status": "priced"}}
```

**Facts** shows the single values. Everything that arrives in an Edit Fields row without a type is text, so `lines` is `"2"`:

```text expected=read step=Facts
{"id":"1042","customer":"Ada Lovelace","lines":"2","total":"39.0","first":"A-1"}
```

And the comment on the card:

```text expected=order-pipeline comments
Order 1042 for Ada Lovelace: 2 lines, total 39.0, first item A-1
```

## When it fails

The note of a failed run reads `"Name" failed: ` and the reason, where `Name` is the definition that failed; open the execution to see the step and its kind of failure ([Failures and their kinds](execution-nodes-failures.md)). Each message below was produced by the test of this page.

| What you see | Cause | What to do |
|--------------|-------|------------|
| `The JSON is not valid (line 2, column 14): Expecting value` | The field **JSON** of **Order** holds a mistake. The editor refuses to save it and says where. | Correct the line and column it names. |
| `The key 'Order' at $.Order is not a variable name (lowercase letters, digits and underscores, starting with a letter, at most 64 characters)` | A key of the top level is not a variable name. Nothing is renamed silently. | Write `order`. |
| `Field 'id': ${var.order.id}: the variable 'order' has no 'id'` | In **ReadOrder** the variable `order` is a text, not an object: the row of **Take** has no type **JSON**, or the object really has no `id`. | Set the type of the row to **JSON**. |
| `Field 'phone': ${var.order.customer.phone}: the variable 'order' has no 'phone'` | The path asks for a key the object does not have. | Compare the path with the object in the step that made it. |
| `Field 'x': ${var.order.items.5.sku}: the variable 'order' has no '5'` | A list has fewer entries; entries are counted from 0. | Use a number that exists (`.length` tells how many). |
| `The script raised KeyError: 'orders' (line 1)` | The script reads a variable under another name. Kind `script_failed`. | Use the name of the variable: `context["vars"]["order"]`. |
| `Invalid fields: variable 'order': lists and objects may be nested at most 3 levels` | The object has objects inside objects inside objects inside objects. | Flatten it, or keep the deeper part as a text. |
| `The script raised KeyError: 'order' (line 1)` | **Order** made no variable at all, because its JSON is too big: over 32 KiB all together, the content becomes the file `json.json` and no variable is set ([Edit Fields in three modes](edit-fields.md)). | Make the object smaller, or work with a file (see below). |

The first two rows are refused when you save the node, the others when the pipeline runs. The failures that do not name a field are in the step **Facts** of the second action; the failed run keeps the steps that came before it, so the first action's result is in the history.

A path never changes the object: `${var.order.total}` reads and a row of **Keep** replaces. An Edit Fields row cannot change one key inside an object. To change a key you build the object again, as the Code node here does.

## Another way

**A file instead of a variable.** A variable is limited (32 KiB for all variables of a run, 3 levels), a file is not that small: a Code node lists it in `result["files"]` and a second Code node opens it as `in/order.json` ([The Code node](code-node.md)). The file stays until the execution ends and is read in the same run. In one definition:

```text example=filed
Trigger.out -> Order.in
Order.pass -> Price.in
Price.pass -> Report.in
Report.pass -> Output.pass
```

Put it into a pipeline of one stage **Build** with one action **OrderFile**:

```text example=filed-pipeline
Trigger.out -> Build.start
Build.start -> OrderFile.in
OrderFile.pass -> Build.end
Build.end -> Complete.in
```

The node **Order** is the node of the same name above. **Price** writes the changed object into a file; **Report** reads it:

```python example=filed-price app
import json

order = context["vars"]["order"]
order["total"] = round(sum(item["qty"] * item["price"] for item in order["items"]), 2)
result = {"files": [{"path": "order.json", "content": json.dumps(order)}]}
```

```text setting=filed.Report.input_files
${node:Price.file:order.json}
```

```python example=filed-report app
import json

order = json.load(open("in/order.json", encoding="utf-8"))
result = {"output": f"Order {order['id']}: total {order['total']}"}
```

The output of **Report**:

```text expected=filed step=Report
Order 1042: total 39.0
```

Use a file when the object is large or when the next node is a Code node anyway. Use variables when later nodes read single values with references (Edit Fields, If, Artifact): a reference reads into a variable or into `data` by a path, and a file has no paths. How files travel is on [Files](passing-data-files.md).

**One definition instead of two.** The hand-over through the output and the input is only needed where two actions must stay apart. In one definition the variable `order` is visible to every later node and **Take** is not needed. Keep two actions when the second one is also used in other pipelines ([Inputs and outputs of an action](actions-inputs-outputs.md)).

## Related pages

[Edit Fields in three modes](edit-fields.md), [Variables and references](variables-and-references.md), [Passing data between nodes](passing-data.md), [Fetching JSON from an external API](recipes-external-api.md), [Worked examples and solution recipes](recipes.md).
