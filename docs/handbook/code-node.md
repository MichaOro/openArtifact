---
id: code-node
title: The Code node
summary: How to run a small Python script in a pipeline, hand its text, values and files to later nodes, read a file in a second Code node, and what to do when it fails.
order: 20
since: 0.1.0
tags: [code, python, files, references, errors]
---

# The Code node

The Code node runs a small piece of Python inside a pipeline. Use it where no other node does what you need: change a text, count things, build a report, write a file. It starts empty at every run, sees the run (the card, the results of earlier nodes) and hands back a text, some values and files.

This page is a set of small examples to rebuild one by one. Every example was run by a test, and the printed output is the real one.

Before you start:

- You need a pipeline with an action (see the [concepts guide](../guides/concepts.md)). Open the action, add a **Code** node from the `+` menu (group Core) and put it between the trigger and the Output.
- A double click on the node opens its settings. The script goes into the field **Code**.
- The Code node runs in the sandbox of the runner. If the instance has no runner, or an operator switched Code nodes off, the node fails with a message that says so (`The Code node runs only in the sandbox: it needs the runner ...`). That is a setting of the instance, not of your script. See [Execution nodes](../guides/execution-nodes.md).

## 1. Hello World

Paste this into **Code**:

```python example=hello
result = {"output": "Hello World"}
```

`result` is how the script hands something back. The key `output` is the text of the node. Run the pipeline: the step of the Code node shows

```text expected=hello
Hello World
```

To use that text in a later node, write `${(Code).output}` in a setting of that node. Try it: add an **Artifact** node after the Code node, choose the operation **Add comment** and put this into **Comment**:

```text setting=hello.text
${(Code).output}
```

After the run the card has a comment `Hello World`. `${(Code).output}` reads: "the field `output` of the node named `Code`". You do not have to type it: type `${` in the field and pick the node and the field from the list the editor offers.

## 2. `result` and its parts

`result` is a dictionary with up to three keys, all optional. No other key is accepted.

| Key | What it is | Reaches the next node as |
|-----|------------|--------------------------|
| `output` | The text of the node. | `${(Code).output}` |
| `data` | An object of values, at most 1048576 characters (1 Mi) as JSON, so a few texts of the standard length fit. The key `files` is reserved. | `${(Code).data.count}` |
| `files` | A list of text files, each `{"path": ..., "content": ...}`. | `${node:Code.file:names.txt}` |

One script with all three, using a list of three names:

```python example=parts
names = ["Ada", "Grace", "Linus"]
result = {
    "output": ", ".join(names),
    "data": {"count": len(names), "first": names[0]},
    "files": [{"path": "names.txt", "content": "\n".join(names) + "\n"}],
}
```

The output is the joined text:

```text expected=parts
Ada, Grace, Linus
```

The data holds the two values:

```json expected-data=parts
{"count": 3, "first": "Ada"}
```

And the node made one file:

```text expected-file=parts path=names.txt
Ada
Grace
Linus
```

A later node reads `${(Code).data.count}` (here `3`) and `${(Code).data.first}` (here `Ada`).

### Without `result`: `print`

A script does not have to set `result`. What it prints becomes the output:

```python example=print
print("Hello World")
```

```text expected=print
Hello World
```

If `result` has an `output`, that text is the output and what was printed is dropped. When a script fails, what it printed so far is kept in the step, so `print` is the way to see where it stopped. A script that prints nothing and sets no `result` is fine too; its output is empty.

## 3. A file out

A file is a piece of text with a name that later nodes can read. The script does not create it itself: it **lists** it in `result["files"]`, and the application keeps it.

```python example=file-out
result = {
    "output": "hello.txt is made",
    "files": [{"path": "hello.txt", "content": "Hello World\n"}],
}
```

```text expected=file-out
hello.txt is made
```

```text expected-file=file-out path=hello.txt
Hello World
```

The step lists the file with its name, size and checksum, never its text.

**Do not write the file with `open`.** This looks right and does not work:

```python
with open("hello.txt", "w") as file:
    file.write("Hello World\n")
result = {"output": "done"}
```

The script runs in a container with a working directory that starts empty and is thrown away when the script ends. A file written there is gone with it, and no later node can reach it. Only what is in `result["files"]` is kept, for the rest of the execution (until it ends, fails or is stopped). So: no `open`, no `file.write`, put the text into `content`.

A file name is a relative path with plain names, such as `hello.txt` or `report/summary.md`: no `..`, not absolute, at most 8 levels. Files are text only. At most 50 files, 1 MiB each and 5 MiB together.

If no other node refers to a file, the step says so ("Files made but used nowhere in this action ..."). That is a hint, not an error.

## 4. A file in: a second Code node

A file of one node is read by another node through a reference. Build two Code nodes, one after the other, and rename them so you can tell them apart: **Writer** and **Reader**.

**Writer** holds the script of section 3 (it returns `hello.txt`).

**Reader**:

1. Open the settings of **Reader** and find the setting **Input files**.
2. Type `${node:` and choose the file of Writer from the menu the editor offers.
3. The line then reads:

```text setting=file-in.input_files
${node:Writer.file:hello.txt}
```

4. In the field **Code** of Reader, open the file under the folder `in/`:

```python example=file-in app
text = open("in/hello.txt", encoding="utf-8").read()
result = {"output": "The file says: " + text.strip()}
```

Run the pipeline. The output of Reader is:

```text expected=file-in
The file says: Hello World
```

How it works: before Reader starts, the application copies the files listed in **Input files** into the folder `in/` of its working directory. The folder is read only. A line can also give the file another name: `name.txt = ${node:Writer.file:hello.txt}` places it as `in/name.txt`. At most 50 input files and 2 MiB together.

The file need not come from a Code node: an **Agent** node that passed leaves its answer as `output.md` (`${node:Report.file:output.md}`, whatever its length), so Reader can open the whole report as `in/output.md`. The [page of the agents](agents-and-prompts.md) builds this with a Workbench node.

**Why `${...}` is never written inside the code.** The settings of a node are filled in by the application before the node runs: `${(Code).output}` in a Comment becomes the text. The field **Code** is not one of them. The code is kept exactly as you typed it, so a `${...}` there stays plain text and Python would not understand it. The code gets what it needs in two ways instead: files through **Input files** and `open("in/...")`, and the run through the dictionary `context` (next section). This is also why the script never holds a secret: the code is stored and shown in plain text.

## 5. Data instead of a file

A file is for text of any size that you want to keep as a file. For a few values (a count, a name, a yes/no) use `data`, and read it in a later node without any file.

A script can read the results of earlier nodes itself, in `context["nodes"]`. It is a dictionary by node name; each entry has `output`, `data`, `outcome` and more. Name the first node **Names** and give it a script that returns data:

```python example=data-out
names = ["Ada", "Grace", "Linus"]
result = {"data": {"count": len(names), "names": names}}
```

```json expected-data=data-out
{"count": 3, "names": ["Ada", "Grace", "Linus"]}
```

The second node (any name) reads it:

```python example=data-in app
info = context["nodes"]["Names"]["data"]
result = {"output": f"{info['count']} names, the first is {info['names'][0]}"}
```

```text expected=data-in
3 names, the first is Ada
```

When to use which:

| You have | Use |
|----------|-----|
| A value for a setting of the next node (`${(Names).data.count}`) | `data` |
| A value for the script of the next node (`context["nodes"]["Names"]["data"]`) | `data` |
| A longer text, a report, something a person reads | `output` or a file |
| Text that a node reads as a file, or that a Workbench keeps | a file |

`data` is limited to 1048576 characters (1 Mi) as JSON. Data that does not fit the run context is left out of it and read whole from the step, so a reference or a later Code node still gets all of it.

`context` is the run as a dictionary. It has `card` (the card the run belongs to: `id`, `number`, `title`, `body`), `vars` (the variables of the run) and `nodes` (the results of the nodes that ran). It is a variable, not a file; it holds no secrets.

## 6. Nodes with the same name, and the reference forms

A reference names a node. When two nodes of one action have the same name, for example two Code nodes that kept the default name `Code`, the editor shows them as `Code #1` and `Code #2`. The number is only a label the editor adds; behind it, the reference points to the node itself, so it stays right when you rename a node.

What this means for you:

- In the editor, pick the node from the list after `${` or `${node:`; you get the right one, shown as `${node:Code #2.output}`.
- A reference typed by hand with a shared name does not work. `${(Code).output}` with two nodes named `Code` fails with the message `${(Code).output}: ambiguous node name "Code": ...; rename one of them`. The fix is the one the message says: rename one of the nodes, or pick the node from the list.
- In `context["nodes"]` the first node of a name has the key `Code`, a second one has the key `Code~` followed by the first 8 characters of its id. Simplest is a distinct name for every node you read from a script.

The forms you will use, at a glance:

| Form | Reads |
|------|-------|
| `${(Code).output}` | The text of the node named `Code`. |
| `${(Code).data.count}` | The value `count` of its `data`. |
| `${node:Writer.file:hello.txt}` | The text of its file `hello.txt` (also the form of **Input files**). |
| `${card.title}`, `${var.name}` | A field of the card, a variable of the run. |
| `${loop.item}`, `${loop.index}` | The current entry in a loop: see the chapter on lists and loops. |
| `${now}` | The time at which the node that holds it runs: UTC, to the second, such as `2026-12-03T09:15:00Z`. It is read every time a node runs, not once per run. |

References are filled in only in the settings of nodes, never in the code of a Code node (section 4). That holds for `${now}` too: `'${now}'` in the code stays those six characters; a script that needs the time reads it with the standard module `datetime`.

## 7. What a script may do, and why

A script is plain Python 3. It runs top to bottom, once per run.

**Imports.** Only these modules of the standard library can be imported: `abc`, `array`, `base64`, `binascii`, `bisect`, `calendar`, `cmath`, `collections`, `contextlib`, `copy`, `csv`, `dataclasses`, `datetime`, `decimal`, `difflib`, `enum`, `fnmatch`, `fractions`, `functools`, `graphlib`, `hashlib`, `heapq`, `hmac`, `html`, `io`, `itertools`, `json`, `math`, `numbers`, `operator`, `pprint`, `random`, `re`, `reprlib`, `statistics`, `string`, `struct`, `textwrap`, `time`, `tomllib`, `typing`, `unicodedata`, `urllib.parse` and `xml.etree.ElementTree` (plus a few of their submodules such as `collections.abc`). `os`, `sys`, `subprocess`, `socket`, `pathlib`, `tempfile`, `urllib.request` and every package from outside the standard library (such as `requests`) are refused with an `ImportError`.

**No commands, no network.** A script cannot start a program, open a connection, or read the secrets and data of the application. To fetch something from the web, use an HTTP node and pass its output on.

**Time and output.** The node has the settings **Timeout (seconds)** (1 to 600, default 30) and **Output limit**. A script that runs longer than the timeout fails with `Timeout after 30 s`. What the script prints is cut at the output limit (never above the 64 KiB of the instance unless the operator changed it) and the text ends with `[output truncated]`.

Files and data have their own limits (section 3 and 5); the output limit does not apply to them.

**Why these limits, and what they are not.** The container is the boundary: it has no network, no data of the application, no secrets, a read-only root file system and limits for time, memory and processes. The list of imports is not a security boundary. It keeps mistakes out (a script that imports `os` by habit), and a determined script might find ways round it; what stops it then is the container. So never treat the list as a promise that code is safe: the text of a file or of a card is input like any other, and whoever wrote it may have put instructions in it.

### A file name that changes every run

A reference to a file names it in full, so it cannot know a name that is made at run time. When the **name** changes, hand it over as data and the **content** as output, and let a node that takes a name from a reference write the file. The Workbench node (it keeps text files with the card) does:

```python example=dynamic-name
import datetime

stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
result = {
    "output": "Report text\n",
    "data": {"name": f"report-{stamp}.txt"},
}
```

```text expected=dynamic-name
Report text
```

```text expected-data=dynamic-name match=true
\{"name": "report-\d{8}-\d{6}\.txt"\}
```

The name changes with every run (for example `report-20261201-143015.txt`), so the test checks the data above against this pattern instead of one value. Add a **Workbench** node after the Code node, operation **Add**:

```text setting=dynamic-name.file_name
${(Code).data.name}
```

```text setting=dynamic-name.source
${(Code).output}
```

File name `${(Code).data.name}`, Content `${(Code).output}`. The file is kept on the card under the new name, and it stays after the execution ends. If the name is taken, the Workbench adds `-1`, `-2` (unless **Overwrite** is on) and says so in the step.

The other direction, a **Workbench Read** that hands a file to a Code node under a fixed name, is the setting **Hand over as**. Set it to `current` and the Code node reads the file whatever it is called:

```text setting=read-current.input_files
${node:Read.file:current}
```

```python example=read-current app
real = context["nodes"]["Read"]["data"]["path"]
text = open("in/current", encoding="utf-8").read()
result = {"output": f"{real} says: {text.strip()}"}
```

```text expected=read-current
notes.txt says: Hello World
```

The Workbench node is named `Read` here, its operation is **Read**, its File name is `notes.txt` (a file that is already in the Workbench of the card, with the text `Hello World`) and **Hand over as** is `current`. `data.path` stays the real name of the file, so the script knows what it got. The step of the Read node says `Read notes.txt (11 bytes), handed over as current`. This is how a loop handles files with changing names (see the chapter on lists and loops).

## 8. Typical errors

A failed Code node shows its reason in the step. The text of the reason is what you can search for. Every message below was produced by a test.

### NameError: a variable that is not defined

```python example=err-name
result = {"files": [{"path": filename, "content": "Hello World"}]}
```

```text expected-error=err-name
The script raised NameError: name 'filename' is not defined (line 1)
```

The script uses a name that nothing has set yet (here `filename`, used before it is given a value). The line number is the line of the script. **Fix:** set the variable before the line that uses it (`filename = "hello.txt"`), or write the text directly (`"path": "hello.txt"`). Python is case sensitive: `Filename` is another name.

### ImportError: a module that is not allowed

```python example=err-import
import os

result = {"output": os.getcwd()}
```

```text expected-error=err-import
The script raised ImportError: The module 'os' is not available in a Code node (only text, data, date, math and regular-expression modules are) (line 1)
```

**Fix:** use a module from the list in section 7, or do the work in another node (an HTTP node for the network). A script has no need of `os` or `pathlib` for files: write them through `result["files"]`.

### The result is not accepted

```python example=err-result-key
result = {"text": "Hello"}
```

```text expected-error=err-result-key
The result of the script does not fit: 'result' has the unknown key 'text': only output, data and files are known
```

**Fix:** use `output`, `data` or `files`. The same message family appears for a `result` that is not a dictionary (`'result' must be an object with output, data and files`), for `data` with the key `files` or one that is too long, and for a file that is not text.

If you forget `result` altogether, nothing fails: the output is what the script printed, which is empty when it printed nothing. The error then shows up in the next node, which finds no `data` or no file.

### A path with `..`

```python example=err-dotdot
result = {"files": [{"path": "../hello.txt", "content": "Hello World"}]}
```

```text expected-error=err-dotdot
The result of the script does not fit: The path '../hello.txt' has an empty, '.' or '..' part: only plain names are allowed
```

**Fix:** a file name is a relative path of plain names: `hello.txt`, `report/summary.md`. Not `..`, not a leading `/`, no backslash.

### A file that is too large

```python example=err-too-large
result = {"files": [{"path": "big.txt", "content": "x" * (1024 * 1024 + 1)}]}
```

```text expected-error=err-too-large
The result of the script does not fit: The file 'big.txt' is 1048577 bytes, more than the 1024 KiB a file may have
```

**Fix:** a file may be 1 MiB (an operator can change the limit of an instance), the files of one node 5 MiB together. Split the content into several files, or return less.

### `FileNotFoundError: in/...`: Input files is empty

```python example=err-no-input
text = open("in/hello.txt", encoding="utf-8").read()
result = {"output": text}
```

```text expected-error=err-no-input
The script raised FileNotFoundError: [Errno 2] No such file or directory: 'in/hello.txt' (line 1)
```

**Fix:** the folder `in/` holds only the files listed in the setting **Input files** of this node. Add the line `${node:Writer.file:hello.txt}` (section 4). Opening a file by its path without listing it never works.

### `returned no file ...`: the file does not exist

```text expected-error=err-missing-file
The input files, line 1: node "Writer" returned no file "hello.txt" (it returned: greeting.txt)
```

This is the reason of the **Reader** node, shown before its script starts: its **Input files** names `hello.txt`, but Writer returned `greeting.txt`. When Writer returned no file at all, the message ends with `: it has none in this execution (a node returns files in result["files"]; they last until the execution ends, ...)`. **Fix:** check the name against what the Writer step lists, and make sure the Writer lists the file in `result["files"]` (a file written with `open` is not one, section 3).

The two scripts of this example, Writer and Reader:

```python example=err-missing-writer app
result = {"files": [{"path": "greeting.txt", "content": "Hello World\n"}]}
```

```python example=err-missing-file app
text = open("in/hello.txt", encoding="utf-8").read()
result = {"output": text}
```

## Where to read more

- [Code](node-script.md): the node reference.
- [Execution nodes](../guides/execution-nodes.md): the settings and limits of every node.
- [ADR-118](../architecture/adr/118-code-node-python-without-commands.md): the Code node and its sandbox. [ADR-119](../architecture/adr/119-files-of-an-execution-and-input-files-for-the-code-node.md): files of an execution and Input files.
- The `i` symbol next to **Code** in the editor shows a short help of the same facts.
