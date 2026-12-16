# ADR-118: The Code node: Python without commands, in a job of its own on the runner

**Status:** Accepted  
**Date:** 2026-11-30  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-075](075-execute-command-node.md) (the name *Code* is used again, now for a different node; Execute Command is unchanged), [ADR-113](113-execution-runtime-with-a-container-per-job.md) (a fourth job kind, `script`, with a stricter policy; the hardening of the other kinds is not touched)  
**Amended by:** [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) (no automatic collection of the working directory, no excerpt of a file in the step, the files are kept for their execution, input files), [ADR-144](144-the-syntax-of-code-is-checked-by-a-register-of-checkers-in-the-sandbox.md), [ADR-185](185-a-code-node-declares-its-input-values-and-its-output-values-and-files.md) (declared input and output values and files of a Code node)  
**Implemented in:** migration `0087_script_node`; `runtime/policy.py` (profile `script`), `runtime/protocol.py` (`JobKind`, `JobOutcome.result`), `runtime/runner.py` (`check`, `container_definition`, `_take_result`), `runtime/job_entry.py`, `runtime/script_host.py`, `engine/script_runner.py`, `engine/results.py` (`ResultFile`, `NodeResult.files`), `engine/executors.py` (`_script`), `engine/code_runner.py` (`LocalRuntime` refuses the kind), `api/graphs.py`, `config.py` (`code_scripts_enabled`), `graph/nodes/script.yaml`, `graph/nodes/_menu.yaml`, `tests/test_script_node.py`, `tests/sandbox/test_script_jobs.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [security](../../guides/security.md), [configuration](../../guides/configuration.md), [extending](../../guides/extending.md); arc42 [5.3](../arc42/05-building-block-view/05.03-backend-components.md), [8.1](../arc42/08-cross-cutting-concepts/08.01-security.md), [8.5](../arc42/08-cross-cutting-concepts/08.05-execution-nodes-safety.md), [9](../arc42/09-architecture-decisions.md), [12](../arc42/12-glossary.md)

## 1. Context

Execute Command ([ADR-075](075-execute-command-node.md), [ADR-113](113-execution-runtime-with-a-container-per-job.md)) runs `sh` or `python` text in a container of its own. It is a node for commands:
it can start programs, it can ask for network and for a workspace of the host, and it can be given secrets. That is the right shape for "run this tool", and the
wrong one for the work the owner did with scripts in the old n8n pipeline: build a context file, write an audit report, shape a summary. That work needs
Python and a place to put the files it makes, and nothing else. In n8n the two are different nodes (*Code* in an isolated runtime with a list of modules,
*Execute Command* as a node of its own); [ADR-075](075-execute-command-node.md) said a real Code node would come later (card #133).

The immediate reason is card #232, a work folder per execution: a script should make files that later go into the folder and that an agent then edits. The work
folder is not built. This ADR builds the node and a seam for the files, not the folder.

## 2. Decision

### 2.1 A new node, Execute Command stays as it is

- A new kind **`script`**, shown as **Code**, in the group *Core* beside Execute Command. Execute Command (kind `code`, switch `OPENARTIFACT_CODE_NODES_ENABLED`)
  and the Execute Command Tool (`code_tool`) are **not changed**; neither is any of their settings, limits or tests.
- **About the name.** Until [ADR-075](075-execute-command-node.md) the node that runs `sh` and `python` was called *Code*; it was renamed to *Execute Command* because *Code*
  suggested a protection it did not have. The name *Code* is taken up again here on purpose, for the node that has the protection: Python only, no
  commands, no network, no secrets. Stored actions never hold the label, only the kind id, so no stored definition changes meaning: a node of kind `code` is still
  Execute Command, a node of kind `script` is Code. The kind id `script` was chosen because `code` is taken and a rename of stored kinds would need a migration of data for no gain.

### 2.2 Python first; JavaScript is not built

Only Python. There is no language setting (a field with one option would be noise): the kind is Python. What JavaScript would need is in section 7; nothing is promised.

### 2.3 No commands

The node has no shell, no `subprocess`, no way to start a program. The text of this section is the honest meaning of that sentence:

- **The boundary is the container** (section 4). It does not depend on what Python does.
- **A list of modules the script may import is depth, not a boundary.** Python cannot be locked from the inside: every allowed module holds references to others
  (`re.enum.sys.modules['os']`), and objects reach functions. The list and the audit hook of section 4.2 make the easy and the accidental ways fail with a clear
  message and the known ways round them fail too; they are implemented and tested, and they are **not** what keeps an attacker out. The tests that show the
  container's own boundaries (`test_the_container_...`) do not run the script host at all.

### 2.4 The same runner and policy, a stricter profile

A Code node's job goes through the same `policy_for` and the same runner as every other job, with the kind `script` in the protocol. The request still only
asks: it names no image, no path, no mount and no option. The runner builds the container from constants. Compared with Execute Command:

| | Execute Command (`code`) | Code (`script`) |
|---|---|---|
| Language | `sh` or `python` | Python only (`python -I`, started by the entry through the script host) |
| Network | off; on only if the node asks, the operator allows it (`OPENARTIFACT_CODE_NETWORK_ALLOWED`) and the runner offers a network | **never**: no setting, the policy ignores a stored one, the request is refused if it asks, the definition is `NetworkMode: none` and `NetworkDisabled` whatever is passed |
| Workspace of the host | by name, read or read-write, as the operator gave it | **none**: the policy ignores a name, the protocol refuses a request with one |
| Secrets, environment | named secrets as environment variables | **none**: the policy refuses secret names, the runner refuses an environment |
| Image | the application's image | the application's image (never the agent image) |
| `/job` | tmpfs, private to the job | tmpfs, private, **`noexec`**: nothing the script writes there can be started or mapped as code |
| Working directory of the code | `/job` (script and `context.json` beside it) | `/job/work`, **empty and private**; the script, the context and the result file are one level up and not readable by the script's own `open` |
| Processes and threads | the operator's limit (default 64) | at most **16**, whatever the operator allows (policy and runner) |
| Time | 1 to 600 s (default 30) | the same |
| Memory, CPU, file size, open files | the operator's limits, clamped by the runner | the same |
| Output | the node's *Output limit* up to the instance's limit | the same, for what the script prints; **files and data have their own limits** (section 2.6) |
| Root file system, capabilities, `no-new-privileges`, random uid, PID/IPC namespaces, no Docker log, an init as PID 1, removal of the container at the end, on timeout and on stop | yes | **the same, unchanged** (`test_a_script_job_container_has_the_hardening_of_every_job...`) |
| Run in the unsandboxed runtime | yes (development only) | **never**: `LocalRuntime` refuses the kind, the executor fails before it |
| Open mode (no API token) | refused unless `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN` | refused too (see question 1 in section 8) |

### 2.5 The switch: `OPENARTIFACT_CODE_SCRIPTS_ENABLED`, on by default, needs the runner

- `OPENARTIFACT_CODE_SCRIPTS_ENABLED` (default **true**) forbids the node when set to `false`: it fails with a message that names the variable, the editor marks the kind
  *Switched off*. It is independent of `OPENARTIFACT_CODE_NODES_ENABLED`: switching Execute Command on or off does not change it (tested).
- It **needs the runner**: with `OPENARTIFACT_CODE_RUNTIME=unsandboxed`, or when the runner cannot be reached, the node fails with a clear message; it never falls back to running
  the script in the application (as with Execute Command, [ADR-113](113-execution-runtime-with-a-container-per-job.md) section 6.5). The menu marks it unavailable when the runtime is not the sandbox.
- **Why on by default**, unlike Execute Command ([ADR-075](075-execute-command-node.md) switched that off): Execute Command can start programs, reach a network and a host directory and
  hold secrets, so its *possible* harm is large and the consent of the operator is the right gate. A Code node can do none of that: with no network, no
  application data, no secrets, no host directory and no programs, its worst case is use of CPU, memory and time inside the limits, and files that the application checks.
  The default follows the risk. An operator who does not want it sets one variable. If the runner is missing (the default compose file has it), nothing runs.

### 2.6 Input and output

- **Input.** The script sees **`context`**: the run as a dictionary, exactly what `context.json` is for Execute Command (`vars`, `card`, `nodes`, `inputs`). It is not a file the script can
  open (the entry keeps it outside the working directory); it is a variable.
- **Output.** The script sets **`result`** to an object with the optional keys `output` (text), `data` (an object) and `files` (a list of `{"path", "content"}`). Nothing else is
  accepted. What the script **prints** is the node's output when `result` has no `output`; its exceptions are reported by their type, their message and the line of the script, never as
  a stack of the application's modules.
- **The channel.** The host writes `result` to a file, the entry reads it (regular file only, no link followed, bounded to 16 MiB) and writes one line on its own stderr
  (`OPENARTIFACT_RESULT:` and the JSON); the script's stdout and stderr are both the container's stdout. The runner takes the line out of the entry's stderr into
  `JobOutcome.result`. A result beyond the bound is an error, never half of one.
- **The contract** (`engine/results.py`): the node's result is the usual `success`, `outcome`, `reason`, `output`, `data`, `attempts`, `duration_ms`, `error_kind`. A script that raises is `script_failed`
  with the reason `The script raised KeyError: 'x' (line 4)`; a result that does not follow the contract is `result_invalid` with the part and the reason; a result that never came is `result_missing`; the
  time limit is `timeout`; the runner's refusals keep their kinds (`unavailable`, `permission_denied`).
- **The checks happen in the application**, on a parsed JSON text, never in the container:
  - `data`: an object of at most 16 384 characters as JSON (the run context holds 64 KiB for every node together); the key `files` is reserved and refused.
  - `files`: at most **50** files, **1 MiB** each (bytes of UTF-8), **5 MiB** together; text only (a non-string, a NUL character or a lone surrogate is refused); each path is relative, of plain
    segments (letters and digits of any language, `.`, `_`, `-`, space), at most 200 characters, a segment at most 100, at most 8 deep; no `..`, `.`, empty segment, absolute path, drive letter,
    backslash, leading or trailing space, trailing dot or non-normalised Unicode; no two paths that differ only in case; no path that is both a file and a folder. A refused result keeps no file.

### 2.7 The files of a result (the seam for card #232; kept by ADR-119)

- The checked files are on **`NodeResult.files`** (a list of `ResultFile(path, content)`, both checked). The engine's runner holds that object when the step ends; whoever builds the work folder takes the files there.
- The run context gets **`data["files"]`**: for each file its `path`, `size` (bytes) and `sha256`, never the content, so a later node can ask `${(Code).data.files.0.path}` and the context stays within its 64 KiB.
- The step's **`detail`** shows, for each file, `path`, `size` and `sha256` (the *Files made* block), never an excerpt of the text (taken back on 2026-12-01: the content is seen by giving the file to a later node, [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md)).
- Where the content lives while the action runs is decided by ADR-119 (a table, removed when the action ends); this ADR stops at `NodeResult.files`.

### 2.7a Files the script writes but does not return (decision of 2026-12-01)

**There is no automatic collection.** Only `result["files"]` makes files. An earlier version of this node took every regular file of the working directory when `result` had no `files` key; that was taken back the same day, and its code (`collect_work_files` in the host, `check_collected` and the `work_files` of the envelope in the application) and tests are removed.

**Why.** A script that writes a file and does not return it loses it when the container ends. That is intended: the script says what its result is, and the rest is scratch. A collection by guess would put files into the run that the author never named, would need the host to walk the working directory
(links, pipes, sizes, depth: a second code path to harden) and would make a scratch file a possible failure of the node. The remedy for a lost file is one line in the script, and the help of the field *Code* says so. [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md) takes the files that *are* returned and makes them usable in the rest of the action.

### 2.8 The interface

The node is drawn from its manifest (`graph/nodes/script.yaml`), with the settings *Code* (type `code`, as Execute Command), *Description*, *Timeout (seconds)*, *Output limit* and the shared
*If the node fails* and *Retry on fail*. It has no setting for language, secrets, network, workspace or variables, and the API refuses one (422). The effect for the dry run is `none`: the node works on the run's own context
and nothing else, so a dry run runs it. Texts: English in the manifest, German in `de.json`.

### 2.9 No link to agents

The Code Tool of an agent (`code_tool`) is unchanged and is not part of this decision.

## 3. Threat model of the new node

Whoever can edit an action decides the script ([8.5](../arc42/08-cross-cutting-concepts/08.05-execution-nodes-safety.md)). The script is hostile code: it may try to

| Goal | Where it is stopped |
|---|---|
| reach the network, the metadata service, other containers, the host | the container has no interface but `lo` (`NetworkMode: none`), whatever the script does; also `socket` and `ctypes` are refused in process |
| read the database, the data volume, the application's files, the runner's socket, Docker | none of it is in the container (no volume, no socket); the image's `/data` is empty and closed; the script's file access is also limited to its working directory |
| read the secrets or files of another job | PID, mount and IPC namespaces; every job a random uid and a `/job` of its own; this job has no secrets at all |
| write outside its working directory, keep a file | read-only root; `/job` and `/tmp` are private tmpfs and go with the container |
| start a program, load native code | no shell; `/job` is `noexec`; in process: no `subprocess`/`os.system`/`fork`/`exec`, and a module can only be loaded from the standard library |
| use all CPU, memory, processes or time | cgroup memory without swap, at most 16 processes, CPUs, ulimits, a wall-clock timeout that removes the container |
| fill the output or the result | output limit per stream; result bounded to 16 MiB on the channel and checked to 5 MiB of files |
| put something harmful into the application through the result | the result is parsed as JSON text and checked field by field; paths are not used by the application today (the seam) and are checked now so that they cannot be later |
| make the application crash or show internals | the application treats the runner's answer as untrusted data; an exception reaches the user as type, message and line, from the script's own frames |
| ask the runner for more than the node may | the request has no field for it: a request that asks for network, secrets or a workspace is refused, and the runner builds the container from constants |

## 4. What the measures protect and what they do not

### 4.1 The container (the boundary)

The container is the boundary, with the hardening of [ADR-113](113-execution-runtime-with-a-container-per-job.md) section 6.2 unchanged and the additions of section 2.4. It protects against everything the table above
says for the container, as far as the container runtime enforces it. It does **not** protect against a kernel or runtime exploit (the possible later step is a runtime such as gVisor for job containers); against the
runner being controlled by someone else (it holds the Docker socket, [ADR-113](113-execution-runtime-with-a-container-per-job.md) section 8); against CPU and memory use inside the limits, which a script may use up to its time limit.

### 4.2 The two layers in the process (depth)

`runtime/script_host.py` runs the script and narrows what its own code can reach:

1. **The list of modules** (`ALLOWED_MODULES`): `json`, `csv`, `re`, `datetime`, `calendar`, `time`, `math`, `cmath`, `statistics`, `decimal`, `fractions`, `random`, `string`, `textwrap`, `collections`, `itertools`, `functools`,
   `operator`, `copy`, `dataclasses`, `enum`, `typing`, `unicodedata`, `difflib`, `hashlib`, `hmac`, `base64`, `binascii`, `html`, `urllib.parse`, `xml.etree.ElementTree`, `io`, `struct`, `heapq`, `bisect`, `array`, `numbers`, `pprint`, `contextlib`, `abc`, `fnmatch`, `graphlib`,
   `reprlib`, `tomllib` (the full list is in the file). Everything else, `os`, `sys`, `subprocess`, `socket`, `ctypes`, `importlib`, `pathlib`, `shutil`, `tempfile`, `pickle`, `threading`, `asyncio`, `urllib.request`, is refused by `import` and by `__import__`.
   A script has a copy of the builtins in which `open` opens files in the working directory only and `input`, `breakpoint`, `help`, `exit` and `quit` do not exist.
2. **An audit hook** (`sys.addaudithook`, which Python code cannot remove) refuses the action itself: `os.system`, `subprocess`, `fork`, `exec`, `os.kill`, `chdir`, `link`, `symlink`; every `socket`, `ctypes` and network-client event; opening a file
   (reading the standard library only for the import machinery, nothing installed beside it, writing only in the working directory) and listing a directory; loading a module that is not in the standard library; `gc`, `mmap`, `multiprocessing`, `sqlite3`.
   It holds no reference to a name of the host module or of the builtins at the time of an event (everything is bound when it is made).

**What this protects:** a script that imports `os` by habit or by copy and paste fails at once with a message; the common ways round the list (the real builtins through a function's globals, `importlib.import_module`, `io.open`, an allowed module's
imported `os`) are refused at the action and tested for it; a script cannot load native code it wrote. It also keeps the application's code and its dependencies, which are in the image, out of the script's reach.

**What it does not protect against:** Python is not a language one can lock from the inside. The list is a list of names, not of capabilities; a script can reach objects of any module through the objects of an allowed one. The audit hook refuses the events CPython raises; it does not
see what C code does without raising one, it is a deny list of events (a new way that CPython adds is not in it until someone adds it), and a script that finds a way to remove or bypass a hook (the known ways need `ctypes`, the `gc` module or memory access, which are all refused here, but that is not a proof) is only
stopped by the container. **Do not rely on these two layers for anything the container does not already stop.** They are there so that a mistake is an error and an attack has to do more than `import os`. The container's own tests (`test_the_container_...` in `tests/sandbox/test_script_jobs.py`) run a probe in the very
container definition, without the host, and show the boundary alone.

### 4.3 Not done

- A **memory or time limit inside the process** (the container's cgroup and wall-clock limit are the limits).
- **No JavaScript**, no other language, no packages: the script has the standard library only, no `pip`, no network to fetch anything.
- **Binary files**: version 1 takes text only.
- **No `vars`** (the Execute Command way to set variables): a Code node returns `data`; setting variables is not part of version 1.
- **No storage of the file contents** (the seam only, section 2.7), no table, no work folder.
- **No setting for the allowed modules** per node or per instance: the list is in the source.
- No link to agents (section 2.9).

## 5. The path of a job

Application: `policy_for("script", ...)` (python, no network, no workspace, no secrets, at most 16 processes) → `SandboxRuntime` writes a `JobRequest` of kind `script` → runner `check` (refuses network, workspace, secrets, another language)
→ `container_definition(..., "script")` (the application's image, `NetworkMode: none`, `/job` `noexec`) → container: `job_entry` writes `script.py` and `context.json` in `/job`, makes `/job/work`, starts `script_host.py` there →
the host reads script and context, opens the result file, installs the audit hook, runs the script with the guarded builtins → the entry reads the result and writes it on its stderr → the runner takes it out into `JobOutcome.result` → the application (`engine/script_runner.py`) checks it
and builds the node's result.

## 6. Considered and rejected

- **A mode of Execute Command** (language `python-restricted`): it would put two policies into one node and one setting set; a node with no network setting at all is easier to reason about and to audit. Rejected.
- **A second image for scripts**: the application's image already has Python and the host; a second image is a second thing to update. Not needed for Python.
- **A module allow-list as the boundary** (RestrictedPython, a custom AST check): such lists are known to be broken by the language; they were treated as depth from the start.
- **The files in `data.files` with their content:** the run context is limited to 64 KiB; 5 MiB there would cut the context of every node or fail the next job (a request holds at most 4 MiB). The listing is in `data`, the content on `NodeResult.files`.
- **The result as the last line of stdout** (the Execute Command protocol): bounded by the output limit and the 8 KiB tail; a file result needs a channel of its own.

## 7. Later: JavaScript

Not promised, not built. What it would need, soberly:

- **A runtime in the image.** The application's image is `python:3.12-slim` with no Node. Either Node is added to the image that every job uses (it grows by the size of a Node runtime, not measured here, in the order of
  tens to a hundred megabytes unpacked, and every Python job and the application carry it), or a **second job image** with Node is built next to the agent image ([ADR-116](116-external-coding-agents-through-the-runner.md) did this for the CLIs): a `RUNNER_SCRIPT_IMAGE_JS` setting, a
  `language` in the request that chooses among two fixed images (never a name from the request), a check at start that the image exists.
- **A host of its own.** The guard of this ADR is Python; a Node host needs its own: a list of modules, a way to refuse `child_process`, `net`, `fs` outside a directory. Recent Node versions have a permission model (`--permission` with allowed paths), which may serve
  as the second layer; it must be checked for the version in use and it too is depth next to the container.
- **Maintenance.** A pinned digest of the base image, its Dependabot entry, security updates of a second runtime, a second set of boundary tests, and the policy table of this ADR repeated for it.
- **Product questions.** Packages (`npm`) cannot be installed without network; the standard library of Node is small compared with Python's, so many scripts of the n8n kind would want packages.

A decision to build it should be a new ADR with the measured size and the tests.

## 7a. Addendum: the help of the field Code

The (i) of the field *Code* opens an overlay with how to write the script (what it sees, `result`, `print`, files, the allowed imports, the limits) instead of a tooltip. The mechanism is general (a manifest setting's `help_doc`, `docs/guides/extending.md`); the list of
imports is derived from `ALLOWED_MODULES`, so it cannot differ from the host.

## 8. Consequences and open questions

- The owner gets a node that can make documents and data without commands, with no consent switch to flip and no network to fear; Execute Command remains for what needs commands, secrets or a network.
- The runner's protocol gains a job kind and a result field; the hardening of the three older kinds is unchanged (their tests pass unchanged; `tests/sandbox/test_boundaries.py` and `test_engine_sandbox.py` were run against the new image).
- The node cannot run in development without a runner; `docker compose` provides one. A test of the node through the engine uses a fake runtime named `sandbox`.

Open questions for the owner (the smallest safe variant is in place):

1. **Open mode.** A Code node is refused when no API token is set, like Execute Command, although its harm is small. Allowing it without a token would be a one-line change; refusing is the safer start.
2. **Default of the switch.** On, with the reasons of section 2.5. Off would match Execute Command and cost one line in `.env`.
3. **Where the file contents live** until card #232: answered by [ADR-119](119-files-of-an-execution-and-input-files-for-the-code-node.md): in the database for the execution that made them, removed when it ends; the step keeps path, size and checksum and no excerpt.
4. **The list of modules** (section 4.2): is something missing for the old n8n scripts (for example `zipfile`, `pathlib`, `tempfile`, `uuid`, `zoneinfo`)? Each needs a look at what it exposes.

## Update (2026-12-06): the text of a Code node can be checked before it runs

The text of a Code node can be checked for syntax errors without running it: the button *Check syntax* in its code field and the check before publishing compile it in a job of the runner ([ADR-144](144-the-syntax-of-code-is-checked-by-a-register-of-checkers-in-the-sandbox.md)). The job is the fixed program of the checker, the text is its data; the Code node's own job kind and its profile are not touched.
