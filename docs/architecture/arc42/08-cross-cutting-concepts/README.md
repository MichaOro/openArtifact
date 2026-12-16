# 8. Cross-cutting Concepts

Concepts that apply to several building blocks.

| Section | Content |
|---------|---------|
| [8.1 Security concepts](08.01-security.md) | Threat model, layers, access token, sessions, request hardening, credentials, container, execution nodes |
| [8.2 Error handling](08.02-error-handling.md) | Response shapes, `ArtifactError`, handlers, node failures, persistence rule, fail-fast |
| [8.3 Logging and observability](08.03-logging-observability.md) | Logging, masking of tokens and credential values, health check |
| [8.4 Board concepts](08.04-board-concepts.md) | State ownership, ordering, integrity, tokens, a11y |
| [8.5 Execution nodes and their safety](08.05-execution-nodes-safety.md) | Execute Command node limits and gaps, HTTP node SSRF guard, open-mode refusal |
| [8.6 Credential store](08.06-credential-store.md) | Encryption, key, access paths, limits, no rotation |
| [8.7 History and retention](08.07-history-and-retention.md) | Run vs execution, retention policy, growth, events |
| [8.8 Accessibility scope](08.08-accessibility-scope.md) | What works by keyboard and screen reader, what does not |
| [8.9 Handling red tests](08.09-handling-red-tests.md) | When a test may be changed (evidence from the code or the documentation), flaky tests are timing problems; binding for every contributor |
| [8.10 Test strategy](08.10-test-strategy.md) | Tiers `core` and `extended`, blocks, the rules for a change: rank the tier when adding a test, every file in a block, a new block when a block passes about 30 minutes, memory |
| [8.11 Content strings: one standard length](08.11-content-strings-one-standard-length.md) | One content length for every content string, 100,000 characters by default, the user raises it up to 250,000 (ADR-178), no lower limit, long values are files or restored whole, the card of a run, carried results, what stays outside |
| [8.12 Names of declared values](08.12-names-of-declared-values.md) | One module (`validation/names.py`) for the rule of a name, profiles, the editor reads the same rule from the page, what stays outside |
