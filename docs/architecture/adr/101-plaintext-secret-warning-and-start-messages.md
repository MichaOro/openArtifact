# ADR-101: A warning for a secret typed into a node, understandable start messages, and loopback as the default address

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-082](082-references-by-id-and-the-publish-check.md) (the publish check also warns about a secret written in plain text), [ADR-094](094-one-process-per-data-directory-lock.md) (the checks before the start come before the lock of the data directory), [ADR-007](007-docker-distribution.md) (the image sets the bind address itself; the default of a native start is loopback), [ADR-106](106-uncontrolled-endings.md) (its window logic is reused for the findings of the start, addendum 2)  
**Amended by:** [ADR-102](102-secrets-only-through-credentials.md)  
**Implemented in:** `graph/secret_scan.py` (the shapes), `graph/preflight.py` (`_Checker.check_plaintext`, `check(..., secret_values)`), `credentials/store.py` (`SecretStore.plain_values`), `api/graphs.py` (check and publish pass the values), `start_check.py` and `cli.py` (the checks before the start), `config.py` (`host`), `Dockerfile` (`OPENARTIFACT_HOST`); addendum 2: `startup_findings.py`, `startup_findings_service.py`, `models/findings.py`, `alembic/versions/0098_startup_findings.py`, `api/startup_findings.py`, `engine/storage.py`, `app.py`, `static/js/components/findings-model.js` and `findings-overlay.js`, `templates/components/system_modal.html`  
**Affected chapters:** guides [security](../../guides/security.md), [operations](../../guides/operations.md), [configuration](../../guides/configuration.md), [reverse proxy](../../guides/reverse-proxy.md)

## 1. Context

Card #163 (secrets, safe start, history) was reduced for the single-user operation (one person who is also the admin, the application in Docker). Three
things stayed that are small and protect against the usual mistakes: a token typed into a node is published with the version and kept in every copy; a
start by hand with a taken port or a database that was not migrated ends in a traceback or in a server that runs without tables; and a start by hand
listened on every network address by default.

## 2. Decision

- **A secret in plain text is a warning of the publish check.** `GET .../check` and the refusal of a publish without `acknowledge` (ADR-082) add the
  warnings `secret_value_in_text` and `secret_in_plaintext`; the owner confirms them like every other warning, they never block a publication. Looked at
  are the texts of the published content of each node (its configuration: scripts, HTTP url, headers and body, prompts, trigger defaults); **mocks are not
  looked at** (they are not published, ADR-087).
  - **The value of a stored credential** (8 or more characters) found in a text: *a text contains the value of the credential 'NAME': use a reference
    (`${secret:NAME}`) instead*. The values are decrypted on the server for the comparison only (`SecretStore.plain_values`, once per check, a value that
    cannot be read is skipped) and never returned, stored or logged; only the credential's **name** appears.
  - **Known shapes** (`graph/secret_scan.py`, pure): GitHub tokens (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`), `sk-…` keys, AWS access key
    ids (`AKIA…`), Slack tokens (`xox…`), Google API keys (`AIza…`), private key blocks, in every text; and in HTTP and Code nodes (and their tool
    nodes) also an `Authorization: Bearer <token>` line and `password=`/`passwd=`/`secret=`/`api_key=`/`token=` assignments with a value of 8 or more
    characters. The message names the **kind** (*a text looks like a GitHub token written in plain text …*), never the text found.
  - **Not flagged:** references (`${secret:NAME}`, `${input.x}`, `${node…}`, `{{…}}`, `$VAR`) and obvious placeholders (`xxxx`, `<token>`, `your-token`,
    `changeme`, `example`, runs of one or two repeated characters), short values.
  - Only graphs (pipelines and actions) have a publish check; agents and guards publish without one and are not covered.
- **The `openartifact` command says why it cannot start** (`start_check.py`, called by `cli.py` before uvicorn): a **taken port** (a bind test on the
  configured host and port) and a **database that is not at the revision of the code** (the revision in `alembic_version` against the head of the
  migration scripts) are one sentence with what to do and the exit code 2. A database newer than the code says so. A data directory **without a database
  file** is a new installation and passes (as before: the application creates the file); where the migration scripts cannot be found the database is not
  judged. A file that exists but has no revision (the empty file an earlier start created) counts as *behind*. The Docker entrypoint migrates first, so
  the check always passes in the image; the lock of the data directory (ADR-094) is taken later by the application, a second process for the same directory
  most likely fails on the port first.
- **The default bind address is `127.0.0.1`** (`Settings.host`, it was `0.0.0.0`): a start by hand is reachable from the local machine only. **The image
  keeps working** because the `Dockerfile` sets `ENV OPENARTIFACT_HOST=0.0.0.0` (inside the container the application must listen on every address, or the
  published port does not arrive); the compose file publishes it on `127.0.0.1` only (`OPENARTIFACT_BIND`) as before, the health check calls
  `localhost` inside the container, and the CI smoke test runs the image without its own host setting. To reach an instance from the network the operator
  publishes the port deliberately (`OPENARTIFACT_BIND`) or puts a proxy with TLS in front; a native start that must be reachable sets
  `OPENARTIFACT_HOST` explicitly (and a token).

## 3. Consequences

- A token typed into a node is called out before it is published, once; the owner may still publish (a test token, a public key).
- A person who started the application by hand and relied on it listening on every address must now set `OPENARTIFACT_HOST=0.0.0.0` (or run it in
  Docker). The documents that told a workstation start to set `127.0.0.1` no longer need to.
- An unmigrated database no longer starts as a server without tables in a native start; it stops with the sentence to run `alembic upgrade head`.
- The scan is a recognition of shapes, not a proof: a secret that looks like none of them and is not stored in the credential store is not found.
- Not part: a list of allowed targets and roles of access tokens (stay on card #163 for later), a check for agents and guards.

## Addendum 2 (2026-12-02, card #295): the start says out loud what is wrong or weak, and the window shows it until it is acknowledged

> Superseded in part by [ADR-106](106-uncontrolled-endings.md) addendum 3: the findings are now a section of the one window for what the system reports, and the close button and Escape no longer acknowledge them.

**Context.** The checks above stop the start for a taken port and a database that is not at the revision of the code, and nothing else is said: a data
directory the application cannot write ended in a traceback, and a misspelled setting name (`OPENARTIFACT_API_TOCKEN`) was ignored without a word
(`extra="ignore"` of `Settings`), so the token the owner thought was set was not. The security warnings of `Settings.security_warnings()` were a line in a log nobody reads.

**Decision.**

- **What stops the start stays an error with the exit code 2** (`start_check.problem`, now first): the data directory (or, when it does not exist yet,
  the nearest existing directory it would be made in) is not a directory or not writable for this user, or the database file in it cannot be read and
  written. Everything else is a **finding**, which does not stop the start.
- **Findings** (`startup_findings.collect`), each with a `code`, a `severity`, a `subject` (a name or a path, never a value) and an English sentence:

| Code | Found when | Severity |
|---|---|---|
| `unknown_setting` | a name with the prefix `OPENARTIFACT_` in the environment or the `.env` file is not a setting (the case does not matter), not one of the compose file's own (`BIND`, `PUBLISHED_PORT`, `TAG`, `AGENT_IMAGE`, `AGENT_NETWORK`, `AGENT_TOOLS_VOLUME`, `DOCKER_SOCKET`) and not the runner's (`RUNNER_*`); with the closest known name (a `difflib` ratio of 0.8) as *Did you mean ...?* | `warning` with a suggestion (a typo, most likely), `notice` without (may be another tool's variable) |
| `security_warning` | `Settings.security_warnings()` has a sentence (a token or key with few different characters, a token without `OPENARTIFACT_ALLOWED_HOSTS`) | `warning` |
| `runner_directory` | Execute Command is on, the runtime is `sandbox` and the directory of `OPENARTIFACT_CODE_RUNNER_SOCKET` is not there or not readable (the volume of the runner is not mounted) | `warning` |

- **Stored** in `startup_findings` (migration 0098, a plain `CREATE`; classified in `engine/storage.py` as a visible table: unchanged findings are one row,
  the acknowledged ones are capped at 200). The **fingerprint** (SHA-256 of the kind and the sentence, unique) identifies a finding across starts: an
  unchanged one keeps its row and its acknowledgement and does not come back, a changed one (another name, another advice) is a new row and is shown, one that is gone is
  deleted unless it was acknowledged. Every start writes every finding to the log (`openartifact.startup`, stdout); only a **new** finding goes to the security events
  (`startup.finding`, actor `system`, target the subject, detail `code`, `severity`, `suggestion`), so a start does not repeat it.
- **Never a value**: a finding names the setting, never reads its value into a sentence; the tests search the list, the log, the events and the database for the values set.
- **Shown** in a window on every page until it is acknowledged, **information only**: rows with a severity chip, the explanation (in the user's language
  for the kinds above, the server's sentence for a security warning) and the day; a button *Acknowledge* per row and *Acknowledge all* in the footer; no menu, no
  open, no rerun, no selection, a row is not a button. The acknowledgement logic is the one of ADR-106 (stored on the server, so for every browser; the close button and Escape
  acknowledge all that are listed; the backdrop, a reload and focus changes do not; the focus lands on the heading; the first 600 ms ignore a click). **Only the browser acknowledges**: `POST
  /api/startup-findings/acknowledge` refuses a request with a Bearer header (`403`, like the assistant's routes), and nothing is on `/api/v1` or in MCP.
- **Reuse (the choice).** The window of ADR-106 is **not changed**. The new window shares what that window exports or builds on: the arming delay and the page rule
  (`uncontrolled-model.js` `ARM_MS`, `isArmed`, `mayShow`, re-exported by `findings-model.js`), the shared `Modal`, the card body and chip of the long row, the events connection, the
  request helper and the styles of `uncontrolled__*`. Its own class (`UncontrolledOverlay`) holds the open/close/arm logic inside it together with actions of its own; extracting a base class
  from it would change that window and is left to a later refactor (the findings window repeats about 40 lines of that logic, marked in its header).

**Consequences.** A typo in a setting name is reported at the next start and in the window of the next page, with the name to use. A start that cannot write its
data directory says so in a sentence. Not part: other environment names than the prefix, values (a wrong value already refuses the start through the validation of `Settings`), a
check of the runner's reachability beyond its directory, and coordination with the window of ADR-106 (both can be open at the same time; the later one is on top).

## Addendum 3 (2026-12-02, card #294): findings that arise while the application runs

The findings of addendum 2 are not only the ones of the start: a failed pass of the background cleaning raises the finding `cleaning_failed` (the window is titled *System findings*) and a later pass that works withdraws it. See ADR-106, addendum 4.

## Addendum 4 (2026-12-02, card #369): one more finding that arises while the application runs

Card rules that move one card in a loop raise the finding `rule_loop` (ADR-106 addendum 5; named by the number of the card, no content of it). It is a runtime code like `cleaning_failed`: a start does not delete it.

## Addendum 5 (2026-12-04): refused distributions are findings

Every distribution the core refuses (`Registry.refused`) is the finding `distribution_refused` (severity warning, subject the distribution, a sentence with name, version and reason; it carries the kind of an error, not its text). It is no runtime code: it disappears at the start in which the refusal is gone. A failing contribution of distribution 0 or of the core still stops the start, now with one sentence and the exit code 2 like a data directory that cannot be written. See ADR-131 addendum 14.
