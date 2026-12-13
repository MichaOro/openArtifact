---
id: execution-nodes-conditions
title: Conditions in detail
summary: The six condition types of the If node, the operators of each, how a text is converted, how groups combine conditions and which limits apply.
order: 806
since: 0.3.0
tags: [if, conditions, operators, string, number, boolean, datetime, array, object]
---

# Conditions in detail

The [If node](node-if.md) decides by a tree of conditions. This page is the reference of that tree: what a condition is made of, the operators of each type and the rules for converting texts. Before 0.3.0 the If node had five fixed rows; they are not read any more, and a node that still has them fails with `old If format is no longer supported: set the conditions again`.

## A condition and a group

A **condition** has four parts: a **type**, a left value, an **operator** of that type and a right value. Both values are texts that may hold references (`${card.title}`, `${(Fetch).data.count}`); they are filled in before the comparison and trimmed of blanks at both ends. A **group** holds conditions and other groups and has a mode:

| Mode | Label in the editor | The group holds when |
|------|---------------------|----------------------|
| `all` | All of these (AND) | every item holds |
| `any` | Any of these (OR) | at least one item holds |

Every condition is evaluated, there is no early stop, so the step shows the result of each one. A condition that cannot be evaluated makes the group above it, and the node, undecided: the node fails (see below). It is never read as false.

## The type is the conversion

The type says how the two texts are read. `5` is a number under **Number** and a text under **String**. Choose the type that matches the data.

### String

Operators: `equals`, `not equals`, `contains`, `not contains`, `starts with`, `ends with`, `is empty`, `is not empty`. `is empty` is true for a text that is empty after trimming. The setting **Case sensitive** of the node applies to String conditions only; when it is off, both sides are compared without regard to upper and lower case.

### Number

Operators: `=`, `!=` (shown as ≠), `>`, `<`, `>=` (≥), `<=` (≤), `is empty`, `is not empty`. A number is a sign, digits, one decimal separator and an optional exponent: `42`, `-3.5`, `1e3`. There is no thousands separator. The decimal separator is `.` unless the personal setting `decimal_separator` is `,`; a run takes the setting at its start and keeps it, and the other character in a number is an error. The settings window of the editor does not offer this setting yet; it is part of the personal settings of the application.

### Boolean

Operators: `is true`, `is false`, `is empty`, `is not empty`. The left value must be `true` or `false` in any case. These operators take no right value.

### Date & Time

Operators: `is equal to`, `is before`, `is after`, `is before or equal`, `is after or equal`, `is empty`, `is not empty`. A date is written `2026-12-07`, with a time `2026-12-07T09:30`, `2026-12-07 09:30:15` or with a fraction of a second. A time zone such as `Z` or `+01:00` is checked but not converted: the clock as written counts. A whole number is read as seconds since 1970 (UTC); a number that looks like milliseconds is refused.

### Array

The left value is a JSON array, for example the text of `${(Names).data.items}`. Operators: `contains`, `not contains`, `length equals`, `length greater than`, `length less than`, `is empty`, `is not empty`. For `contains` the right value is read as JSON first (`2` is the number, `"a"` the text a); when it is not JSON it is the text itself (`red`). An element is equal when it has the same value: `1.0` equals `1`, `true` is not `1`. The length operators need a whole number on the right.

### Object

The left value is a JSON object. Operators: `has key`, `does not have key`, `is empty`, `is not empty`. The key is a path of keys joined by dots: `a.b`, or `items.0` for the first element of an array. A key with the value `null` is there. A key that itself contains a dot cannot be addressed.

## Examples

Each row is a condition and what it gives. The test of this page runs every row.

| Type | Left | Operator | Right | Result |
|------|------|----------|-------|--------|
| string | Release notes | contains | notes | true |
| string | Release notes | starts with | notes | false |
| number | 10 | > | 9 | true |
| number | 10 | = | 10.0 | true |
| boolean | TRUE | is true | | true |
| datetime | 2026-12-07 | is before | 2026-12-07T09:30 | true |
| array | [1, 2, 3] | length greater than | 2 | true |
| array | ["a", "b"] | contains | b | true |
| object | {"a": {"b": 1}} | has key | a.b | true |
| object | {} | is empty | | true |

## Errors and what they say

A text that does not fit its type makes the node fail with the kind `invalid_input`. The reason names the condition (`items[0]` is the first item of the top group, `items[1].items[0]` the first item of the second item) and the side. Each row below is run by the test of this page.

| Type | Left | Operator | Right | Message |
|------|------|----------|-------|---------|
| number | abc | = | 1 | `left value 'abc' is not a number` |
| number | | = | 1 | `left value is empty (an empty value is not a number)` |
| number | 1,5 | > | 1 | `left value '1,5' contains ','; the decimal separator is '.'` |
| boolean | yes | is true | | `'yes' is not true or false` |
| datetime | tomorrow | is after | 2026-12-07 | `left value 'tomorrow' is not a date or time` |
| array | | is empty | | `left value is empty (an empty text is not JSON: write [] or {} for an empty array or object)` |
| array | {"a": 1} | is empty | | `left value is an object, not an array` |
| array | [1] | length equals | two | `right value 'two' is not a whole number (the length to compare with)` |
| object | {"a": 1} | has key | a..b | `right value 'a..b' is not a key path: write keys joined by '.', like a.b or items.0` |

The cure is the same each time: write a value of the right type, or choose the type that matches the data. To make an empty value mean something, put an `is empty` condition in front of it in an `any` group, or check it with a String condition first.

## Limits

| Limit | Value |
|-------|-------|
| Depth of nested groups | 10 levels (the editor asks before it nests from the fourth) |
| Conditions in one node | 200 |
| Characters in one text of the tree | 500 |
| JSON text of an array or object | 1,000,000 characters, nested at most 20 levels |

A tree over a limit is refused with a message that names the limit, for example `more than 200 conditions`.

Related pages: [If](node-if.md), [Switch](node-switch.md) (which tries a list of rules, each with these conditions), [Failures and their kinds](execution-nodes-failures.md).
