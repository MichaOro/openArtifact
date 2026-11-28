# ADR-101: A warning for a secret typed into a node, understandable start messages, and loopback as the default address

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-082](082-references-by-id-and-the-publish-check.md) (the publish check also warns about a secret written in plain text), [ADR-094](094-one-process-per-data-directory-lock.md) (the checks before the start come before the lock of the data directory), [ADR-007](007-docker-distribution.md) (the image sets the bind address itself; the default of a native start is loopback)  
**Implemented in:** `graph/secret_scan.py` (the shapes), `graph/preflight.py` (`_Checker.check_plaintext`, `check(..., secret_values)`), `credentials/store.py` (`SecretStore.plain_values`), `api/graphs.py` (check and publish pass the values), `start_check.py` and `cli.py` (the checks before the start), `config.py` (`host`), `Dockerfile` (`OPENARTIFACT_HOST`)  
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
