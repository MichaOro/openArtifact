# ADR-102: Secrets only through the credential store: a token shape is refused when it is saved and blocks a publication

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-101](101-plaintext-secret-warning-and-start-messages.md) (the warning for a secret typed into a node is an error for the high-confidence findings), [ADR-082](082-references-by-id-and-the-publish-check.md) (a finding can block a publication for good), [ADR-053](053-canonical-node-configuration.md) (a setting that is saved refuses a token shape)  
**Implemented in:** `graph/secret_scan.py` (`shapes`, `assigned`), `graph/node_types.py` (`refuse_token`, called by `Setting.validate`), `graph/preflight.py` (`BLOCKING_CODES`, `Finding.blocking`, `_Checker.check_plaintext`), `api/graphs.py` (`publish_graph`), `graph/schemas.py` (`FindingRead.blocking`), `static/js/editor/findings.js` (`findingsBlocked`, `hasBlocking`), `publication-control.js`, `components/confirm-dialog.js` (`blocked`), tests `test_secret_fields_inventory.py`, `test_plaintext_secret_check.py`, `e2e/test_plaintext_secret_warning.py`  
**Affected chapters:** guides [security](../../guides/security.md), [extending](../../guides/extending.md), [credentials](../../guides/credentials.md)

## 1. Context

Since ADR-101 the publish check *warns* when a text of a node looks like a secret. A warning can be confirmed, so a token could still be published and
kept in every version. The owner decided (card #174): a secret is kept in the credential store (*Settings › Credentials*) and a node only
**refers** to it (`${secret:NAME}` or a credential field); it is **not possible** to put a token into a node. One user is the admin and the
application is the only place where secrets are kept; importing from an external vault is not planned.

## 2. Decision

- **Two kinds of finding, split by how sure the detector is** (one detector, `graph/secret_scan.py`):
  - **High confidence → an error that blocks a publication.** The value of a stored credential in a text, and the shapes of known tokens (GitHub,
    `sk-…`, AWS access key id, Slack, Google API key, a private key block). The finding is `blocking` (`Finding.blocking`, `blocking` in the check
    answer, codes in `BLOCKING_CODES`). `POST …/publish` answers **409 `secret_in_plaintext`** for it, **also with `acknowledge`**: nothing is
    published, no confirmation helps. The editor shows a notice (the confirmation window without the confirming button) that lists the findings
    and says to use a stored credential.
  - **Heuristics → a warning the owner confirms** as before: an `Authorization: Bearer …` line and `password=`/`api_key=`/`token=`-style
    assignments with a value of 8 or more characters, only in the configuration kinds (HTTP, code and their tool nodes), because a script may have
    such a line for good reasons.
  The messages name the node (in the finding), the **field** and the kind or the credential, never the text found.
- **A token shape is not even saved.** `Setting.validate` (the one place where every setting of every node is validated: texts, lines, code,
  credential names, and the defaults and values of the `fields` and `mapping` settings) refuses a text with the shape of a known token with
  *"'<setting>' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) and refer to it with
  `${secret:NAME}` or a credential field"*. The editor shows that message under the field when the field is left (the app saves on the user's act, not
  per keystroke: `persist-policy.js`); the draft never holds the token. The value of a stored credential has **no shape**, so it can be saved and is
  caught by the publish check; the check is the only place that can compare with the stored values (it does so on the server, never returning or
  logging them).
- **Old drafts** that already hold a token are not touched; their next publication is blocked until the field is changed. **Published versions**
  stay as they are. A **rollback** (*Publish again*) republishes a published version and is not checked. A **mock** is no setting and is not looked at.
- **Inventory as a test** (`tests/test_secret_fields_inventory.py`): every setting of every node kind whose key or label says secret, token, password,
  api key, key or credential is a credential field (`type: credential`) or takes only the NAME of a stored secret (`secret_name`, `secret_names`)
  or a value of the run (`not_secret`); `max_tokens` and `token_budget` are named exceptions. And every setting that takes text refuses a token
  shape. A new node or setting that breaks one of them fails the test (see [extending](../../guides/extending.md)).

### The inventory (state of 2026-11-28)

| Place | How a secret gets in | Protection |
|---|---|---|
| GitHub node and tool, `secret` | a credential field | `type: credential` |
| Postgres node and tool, MCP tool, `secret` | the name of a stored secret | check `secret_name` |
| Code node and tool, `secrets` | names, environment variables of the run | check `secret_names` |
| HTTP node and tool: url, headers, body | `${secret:NAME}` in the text | token shapes refused on save, blocked on publish; heuristics warn |
| Agent prompts, node texts, `not_secret` fields | none wanted | `not_secret` and token shapes refused on save |
| Trigger inputs (default), outputs (value), mappings | a text | token shapes refused on save |
| Agent providers (API key) | typed into the provider dialog | goes to the credential store at once, the provider keeps only the **name** (`agents/providers.py`); a URL with `user:password@` is refused |
| Access tokens of the application | *Settings › Credentials* | hashed, shown once |
| Personal settings, run limits | no secrets | — |
| Mocks (draft only, ADR-087) | a text | not part of a version, not scanned (a known gap, never published) |

No gap was found in the node manifests: every field that takes a secret already was a credential field or a name.

## 3. Consequences

- A token typed into a node cannot be saved, and a credential's value typed into a text cannot be published. The way out is always the credential
  store and a reference, so a rotation works without touching a pipeline.
- A false positive on a token shape (rare: the shapes are long and specific) is worked around with a reference; there is no switch to turn the
  refusal off, on purpose.
- The one-click fix *Replace by `${secret:NAME}`* for a stored value found in a text was **not built**: it needs the exact text of the field in the
  check answer (a text that holds a secret) and a new endpoint. The message names the credential and the field, which is what the owner needs to
  replace it by hand.

## 4. Alternatives considered

- **Keep the warning and ask for a confirmation.** Rejected: the owner wants it impossible, not discouraged.
- **A second detector in the browser.** Rejected: two implementations drift; the server refuses on save and the editor shows its message.
- **Make the heuristics errors too.** Rejected: a script that writes `password=$PASSWORD` or a documentation text would be refused for good.
