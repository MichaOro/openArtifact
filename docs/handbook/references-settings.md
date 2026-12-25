---
id: references-settings
title: Settings areas
summary: Where every setting of the application is, the pages and tabs of Settings with their sections and fields, the settings of the operator, and the page that explains each.
order: 2520
since: 0.1.0
tags: [settings, personal, credentials, providers, operator, environment, tabs, where]
---

# Settings areas

A setting lives in one of three places. This page says which, and for each field of the pages of **Settings** which page of the handbook explains it.

| Place | Who sets it | Where |
|-------|-------------|-------|
| The pages of **Settings** | Whoever is signed in | **LLM providers**, **Credentials** and **Personal** in the navigation |
| The settings of one thing | Whoever edits that thing | The window of a node, the editor of an agent or a guard, the rules of a lane |
| The environment of the installation | The operator | Environment variables with the prefix `OPENARTIFACT_`, read when the application starts |

The settings of a node are on the page of the node ([Index of node kinds](lookup/lookup-node-index.md)); the settings of an agent in [The agents page and the agent editor](agents-definitions.md); those of a guard in [The guard editor](guards-editor.md); the rules of a lane in [Card rules](automation-card-rules.md).

## The pages of Settings

**Settings** in the navigation opens three pages.

| Page | Address | What is there | Page of the handbook |
|------|---------|---------------|----------------------|
| **LLM providers** | `/settings/providers` | The connections to model servers and their models | [LLM providers and models](llm-providers.md) |
| **Credentials** | `/settings/credentials` | The tab **External** (values for other systems) and the tab **Internal** (access tokens) | [The credentials page](security-credentials.md) |
| **Personal** | `/settings/personal` | The tabs below | this page |

## Settings > Personal

The page has the tabs **General**, **Data storage**, **Execution**, **Runtimes** (for the operator only) and **Assistant**. The tab **Assistant** has its own **Save**.

### The tab General

| Section | Field | Page of the handbook |
|---------|-------|----------------------|
| Display | **Mark resolved references** | This page: it highlights `${card.X}` references in the card window and on board cards with a coloured background and shows a legend. Off by default. |
| Display | **Board view**, **Parent progress** | [Board and cards](board-and-cards.md) |
| Display | **Accordions** | This page: whether the accordions of the Grouped view are open or closed until you open or close one. |
| Execution | **Show the emergency stop** | [Stop, rerun and delete](executions-control.md) |
| Execution | **Limit parallel executions** | [The queue and the limits of a run](executions-queue.md) |
| Execution | **Decimal separator** | [Conditions in detail](execution-nodes-conditions.md) |
| Notifications | **Success notifications stay for**, **Information notifications stay for**, **Warning notifications stay for**, **Error notifications stay for**, **Notifications shown at once** | [Notifications and limits](automation-notifications.md) |
| Weighted quota | **Quota**, **Weight of Claude Code**, **Weight of OpenCode**, **Weight of the internal runner** | [The queue and the limits of a run](executions-queue.md) |
| Weighted quota | **Equals** | This page: shown only, worked out from the weights, never stored: how many agents of one kind one agent of another kind takes the place of. |

### The tab Data storage

| Field | Page of the handbook |
|-------|----------------------|
| **Executions kept per artifact**, **Longest stored output of a step**, **Longest stored output of an execution**, **Empty step outputs after**, **Limit for the data of all executions**, **Clean automatically**, **Warn when the database is larger than** | [What is kept and for how long](executions-retention.md) |
| **Workbench after archive** | [Retention rules](automation-retention.md) |

The tab also shows facts about the database and the buttons **Preview**, **Clean now** and **Shrink database** ([What is kept and for how long](executions-retention.md)).

### The tab Execution

The limits of one execution in the first column, the sizes in the column **Sizes**; one **Save** stores both. An execution keeps the limits and sizes it started with. The limits are explained in [The queue and the limits of a run](executions-queue.md), the sizes in [Sizes and limits of data](passing-data-limits.md).

| Field | Meaning |
|-------|---------|
| **Steps per execution** | The most steps one execution may take. |
| **Time limit per execution** | The most minutes one execution may run; 0 is none. |
| **Items per list** | The most items a list node takes in. |
| **Rounds per Repeat** | The most rounds a Repeat node runs. |
| **Workbench files**, **Workbench file size**, **Workbench total size** | What the Workbench of one execution may keep ([The Workbench node](node-workbench.md)). |
| **Runs at the same time** | Shown only: the number of the operator. |
| **Content length** | The longest content text (the text of a card, a comment, a prompt, a text setting of a node), 100,000 to 250,000 characters, default 100,000. A change holds at once for what you save. |
| **Size of a value kept whole** | The largest value an execution keeps whole (a list, a joined text, a package, the rows of a query), 960 to 2,048 KiB, default 960. |
| **Default size of a Build Context package** | The **Size limit** of a Build Context node that sets none, 1 KiB up to the size of a value, default 960 KiB. |
| **Size of a request**, **Inputs of a call** | Shown only: limits of the operator (`OPENARTIFACT_MAX_REQUEST_BYTES`, `OPENARTIFACT_RUN_INPUTS_MAX_BYTES`). |

### The tab Runtimes

Only the operator has this tab. It installs, updates and rolls back the programs of the coding agents (Claude Code, OpenCode). See [Claude Code and OpenCode](agent-tools-runtime-external.md).

### The tab Assistant

| Section | Field | Page of the handbook |
|---------|-------|----------------------|
| Model | **Provider**, **Model** | [Settings of the assistant](assistant-settings.md) |
| Tools | **Enabled tools**, **Allow writes**, **GitHub token** | [Settings of the assistant](assistant-settings.md) |
| Limits | **Requests per session**, **Token budget**, **Time limit**, **Parallel sessions** | [Settings of the assistant](assistant-settings.md) |
| Handbook | **Update handbook** | [The handbook as the assistant's knowledge](assistant-handbook.md) |

## Settings of the operator

The operator sets these in the environment of the installation and restarts the application. A value that is not set has the default shown.

| Variable | Default | What it sets | Page of the handbook |
|----------|---------|--------------|----------------------|
| `OPENARTIFACT_API_TOKEN` | none | The key of the installation, at least 32 characters | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SECRET_KEY` | no key of its own | The key that encrypts stored credentials | [How credentials are stored](security-storage.md) |
| `OPENARTIFACT_HOST` | `127.0.0.1` | The address the application listens on | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_ALLOW_OPEN_NETWORK` | false | Allows an open installation on a network address | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_ALLOWED_HOSTS` | empty | The host names the application answers to | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_PUBLIC_URL` | empty | The public address, for single sign-on | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_COOKIE_SECURE` | `auto` | The `Secure` mark of the session cookie | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SESSION_MAX_DAYS` | 30 | The longest life of a session | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SESSION_COOKIE_PERSISTENT` | false | Whether the session cookie outlives the browser | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SSO_LOGOUT_URL` | (empty) | Where an SSO logout goes when the provider has no end-session address | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SESSION_IDLE_MINUTES` | 10080 | The idle time that ends a session | [Sign-in and access](security-access.md) |
| `OPENARTIFACT_SECURITY_EVENTS_KEEP_DAYS` | 365 | How long security events are kept | [Protection while running](security-running.md) |
| `OPENARTIFACT_MAX_REQUEST_BYTES` | 8388608 | The largest request body | [Errors and status codes](api-errors.md) |
| `OPENARTIFACT_RUN_INPUTS_MAX_BYTES` | 8388608 | The most the inputs of one action together may be | [Sizes and limits of data](passing-data-limits.md) |
| `OPENARTIFACT_DOCS_ENABLED` | true | The interactive page of the API | [The full reference and other resources](api-reference.md) |
| `OPENARTIFACT_MAX_CONCURRENT_RUNS` | 8 | Executions at the same time | [The queue and the limits of a run](executions-queue.md) |
| `OPENARTIFACT_MAX_SSE_SUBSCRIBERS` | 50 | Open live streams | [Live updates and monitoring](executions-monitoring.md) |
| `OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP` | 50 | Executions kept per card | [What is kept and for how long](executions-retention.md) |
| `OPENARTIFACT_CARD_SWEEP_INTERVAL_SECONDS` | 900 | How often the lane rules archive and delete | [Card rules](automation-card-rules.md) |
| `OPENARTIFACT_HTTP_RESPONSE_LIMIT_BYTES` | 1048576 | The largest answer of an HTTP call | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |
| `OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS` | false | Private addresses for the HTTP request node | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |
| `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` | false | Private addresses for tools that connect | [Protection while running](security-running.md) |
| `OPENARTIFACT_CODE_NODES_ENABLED` | false | Execute Command nodes and tool | [Execute Command](node-code.md) |
| `OPENARTIFACT_CODE_SCRIPTS_ENABLED` | true | Code nodes | [Code](node-script.md) |
| `OPENARTIFACT_CODE_NETWORK_ALLOWED` | false | Network for code jobs | [Protection while running](security-running.md) |
| `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` | 512 | Memory of a code job | [Protection while running](security-running.md) |
| `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED` | false | Network for coding agents | [Protection while running](security-running.md) |
| `OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS` | 30 | Shortest interval of a guard | [Guard messages and limits](guards-mistakes.md) |
| `OPENARTIFACT_GUARD_MAX_FIRINGS` | 20 | Firings of one guard in one run | [Guard messages and limits](guards-mistakes.md) |
| `OPENARTIFACT_GUARD_TIMEOUT_SECONDS` | 600 | Time a guard may take | [Guard messages and limits](guards-mistakes.md) |
| `OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS` | 1 | Spacing of heartbeats | [Guard messages and limits](guards-mistakes.md) |

The variables for single sign-on (`OPENARTIFACT_OIDC_...`), for the runner (`OPENARTIFACT_RUNNER_...`) and the key rotation are on [Sign-in and access](security-access.md), [Protection while running](security-running.md) and [How credentials are stored](security-storage.md).

## Related pages

[Numeric limits](references-limits.md), [Technical references and glossary](references.md).
