# ADR-144: The syntax of code is checked by a register of checkers, in the sandbox

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-054](054-node-kinds-as-yaml-manifests.md) (a manifest names the language of a code setting), [ADR-082](082-references-by-id-and-the-publish-check.md) (the check reads the code of a node), [ADR-118](118-code-node-python-without-commands.md) (the Code node's text can be checked before it runs)  
**Amended by:** —  
**Implemented in:** `graph/syntax_checks.py` (`CHECKERS`, `register`, `check_syntax`, `Sandbox`, `SyntaxResult`, `SyntaxJobs`), `runtime/policy.py` (profile `syntax_check`), `graph/manifest.py` (`SyntaxSpec`, `SettingSpec.syntax`), `graph/node_types.py` (`Setting.syntax`), `graph/nodes/code.yaml`, `code_tool.yaml`, `script.yaml`, `graph/preflight.py` (`_syntax_findings`, `code_syntax`), `api/graphs.py` (`POST /api/node-types/syntax-check`), `api/schemas.py`, `app_services.py` (`app.state.code_limits`, set where the engine's limits are made)); `static/js/editor/code-syntax-model.js`, `code-field.js`, `setting-controls.js` (`CodeControl`), `settings-layout.js`, `static/css/forms.css`, `editor.css`; tests `tests/test_syntax_checks.py`, `test_syntax_check_api.py`, `test_syntax_preflight.py`, `test_node_manifests.py`, `tests/js/code-syntax-model.test.mjs`, `tests/e2e/test_code_syntax.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [extending](../../guides/extending.md), [UI catalog](../../guides/ui-catalog.md), arc42 [5.5 Interfaces](../arc42/05-building-block-view/05.05-interfaces.md)

## 1. Context

A mistake in the text of a Code node (a missing colon, an unclosed quote) showed itself only when the pipeline ran and the node failed. The text of a node is
untrusted data: the application does not run it, and it should not parse it either. Parsers have crashed and exhausted memory on hostile input, and a shell text
can only be read properly by a shell. The runner of [ADR-113](113-execution-runtime-with-a-container-per-job.md) already is the place where such text is handled.

Three kinds hold code with a language: Execute Command and its tool choose `sh` or `python` in a setting, the Code node is always Python. A fourth language
must not need a change of the application's core.

## 2. Decision

**One checker per language, in a register.** `graph/syntax_checks.py` holds `CHECKERS`, a map from a language to an `async (text, sandbox) -> SyntaxResult`.
`python` and `sh` are in it; `register(language, checker)` adds one (a language has one). A checker built by `program_checker` is a fixed Python program that
reads `{"text": ...}` from `context.json` and prints one JSON line.

**The manifest names the language of a code setting.** `syntax: {by: language}` (the select setting of the node that holds it) or `syntax: {language: python}` (fixed).
The loader refuses a language without a checker, a `by` that is no select of the kind and a `syntax` on any other type than `code`. `GET /api/node-types` carries
the `syntax` of the setting and `languages`, the languages that have a checker at that moment.

**It runs in the sandbox and never reads the text in the application.** The job is a job of the kind `code` with the profile `syntax_check` (Python, 10 seconds, no
network, no workspace, no secrets, the operator's memory and process limits). The program is a constant of the application; the text travels as the job's data. Python is
compiled with `compile` and never executed; a shell text is written to a file and read with `sh -n`. Without the sandbox runtime or without a reachable runner nothing is
checked: the result is `not_checked` with the reason, which is no error of the text. The answer is checked here: a position that no text can have is dropped, a wrong
type makes the result `not_checked`, a message is cut at 300 characters.

**The button and the route.** `POST /api/node-types/syntax-check` takes `{language, text}` and answers `status` (`ok`, `error`, `not_checked`), `message` and
`line`, `column`, `end_line`, `end_column` (from 1; a column only where the checker knows it: Python does, a shell does not). `422` for a language without a checker, a text over
100,000 characters and a text with a NUL character. An empty text is `ok` without a job. The editor's code field has the button *Check syntax* under it; the answer is a note
(an icon and the text, `role="status"`) and, for an error with a line, a wavy underline on the position, in a layer behind the text. A change of the text removes the underline and
marks the note as old.

**The check before publishing reads the code too.** A syntax error in a node's code is the error `code_syntax` (the node cannot work). Each distinct text is checked once,
within 30 seconds together. What could not be checked is never a finding, because a finding needs an acknowledgement and a runner that is away must not cause one: it is a line of
`notes` in the answer of `GET .../check`. A run start and the assistant's own checks do not read code.

**The code field.** Line numbers that scroll with the text; the field grows with its lines between 10 rows and 70 % of the window's height; the node's window is as wide as the longest
line needs, up to the width of a wide dialog (the second column of a two-column window keeps 20 rem). Tab inserts four spaces in Python, a tab character in a shell text and two spaces in
other code; Escape, then Tab leaves the field.

## 3. Consequences

- A text is checked on request and when publishing, never on every save: saving a draft stays free of the runner.
- A new language is one `register` call and a program; a manifest names it. Distributions do not have a slot for it yet; that is the next step if one needs it.
- The check finds syntax errors only. A name that does not exist, a wrong argument and a module that is not there are found by running.
- The shell checker uses the shell of the application's image (`dash`): a text for `bash` that uses its own syntax is reported although it would run there.
- The underline lies in a layer behind the text area that holds a copy of the text while a mark exists; it is not syntax colouring, and there is none.
