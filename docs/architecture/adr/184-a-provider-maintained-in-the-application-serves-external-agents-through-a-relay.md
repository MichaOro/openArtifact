# ADR-184: A provider maintained in the application serves external coding agents too, through a relay of the application

**Status:** Proposed  
**Date:** 2026-12-13  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (while proposed; on acceptance the relations below become Amends lines on both sides: ADR-116, the update of 2026-12-13 (the free address `ext_gateway` and the secret name `ext_secret` become the choice "own connection") and section 3, first row (the model key is readable in the job); ADR-037 (a provider states the interfaces it offers; a provider kind for OpenCode's own service))  
**Amended by:** —  
**Relates to:** ADR-116 (external coding agents through the runner, with its update of 2026-12-13, card #663), ADR-113 (a container for each job), ADR-037 (agent harness and LLM providers), ADR-042 (the address of a provider is just an address), ADR-024 and ADR-051 (the credential store), ADR-102 (secrets only through credentials), ADR-094 (one process for each data directory), ADR-136 (one owner for each state of the engine), ADR-173 (a fallback model of an agent), ADR-178 (the sizes a user sets), ADR-183 (an external agent on a branch; written the same day)  
**Implemented in:** documentation only (a concept). Section 9 names the files of each increment.  
**Affected chapters:** when built: the handbook pages `llm-providers-setup`, `llm-providers-models`, `agents-external`, `agents-external-gateway`, the guides [security](../../guides/security.md) (5c and 5e), [operations](../../guides/operations.md) and [configuration](../../guides/configuration.md), [deploy/README.md](../../../deploy/README.md), arc42 chapters 5.3 (backend components) and 8.5 (execution nodes and their safety)

References are to symbols and, for the facts of section 2.2, to lines of the branch `integration/external-cli-lifecycle` at `4bd270a5`; lines move, the symbols do not. "Verified" means read in that code or tried on 2026-12-13; section 11 says what was not.

## 1. Title

How a model provider that is maintained once in the application (address, key, models) is used by the external coding agents (Claude Code, OpenCode, later others) as well as by the internal agents, with the key staying in the application, without making any model server reachable from a job and without touching the infrastructure of the host.

**In short (the recommendation).**

1. **One record, two kinds of user.** A provider is defined once (`/api/providers`). Internal agents use it as today. An external agent chooses it with the same two settings, `provider_id` and `model` (a node may override both), instead of a free address and a secret name. No default provider applies to an external run: it must be chosen.
2. **A provider states the interfaces it offers.** New column `llm_providers.interfaces`: a short list of named interfaces (`openai_chat`, `anthropic_messages`, later others), each with its address. `openai_chat` is the existing `base_url`; the others are added by the owner and proved by the connection test. A runtime declares the one interface it speaks (OpenCode `openai_chat`, Claude Code `anthropic_messages`), and a provider fits a runtime when it offers that interface. No vendor is special-cased: LiteLLM is a provider with two interfaces under one host.
3. **The way from the job to the model is a relay in the application.** The job holds a token for this run and nothing else; the application forwards the call to the provider with the stored key. The key never enters a job. The job address and key of option D (hand them over) stay possible only as the owner's own connection (point 8).
4. **The way into the job opens no network.** The application serves the relay on a Unix socket in a named volume that only agent jobs get (read-only), and the job script bridges a loopback port of the job to it. `enable_icc` stays off, the egress profile needs no entry for a model server, the host's ports, firewall and LiteLLM are not touched. Measured on 2026-12-13: a job could not reach a container on its own network; a socket does not depend on that.
5. **The relay forwards model calls only:** `POST /v1/chat/completions`, `POST /v1/messages` and `POST /v1/messages/count_tokens`, and answers `GET /v1/models` itself with the one model of the run. Streams are passed through unbuffered. The request is forwarded as it came; the relay only checks it (the model is the model of the run) and replaces the credential.
6. **A token is worth one run:** one provider, one interface, one model, model endpoints only, until the job's deadline, with rate, size and count limits, revoked when the run ends or is stopped. It exists only in the memory of the application. Stolen from the job it is useless anywhere but on the job's own socket.
7. **No content and no key in any log.** The relay counts requests and bytes and shows the counts in the step; it stores nothing of what a model said or was asked.
8. **The free address and secret of card #663 stay as "own connection"** (an advanced choice), because the way exists, is built and is the only one for a model server that no provider record describes. It is unreleased (0.7.0), so the owner may still drop it (decision 2).
9. **OpenCode:** its free models need no provider record (as today, provider `opencode`, no key); its paid models of OpenCode's own service (Zen) are used when the user maintains a provider of the kind **OpenCode Zen** with a key. By the owner's decision that kind is for OpenCode only.
10. **Order:** eight increments (section 9); the first working run with the maintained LiteLLM provider and OpenCode is after increments 2, 3 and 4; Claude Code follows in 5. Four decisions of the owner (section 10).

## 2. Context

### 2.1 The owner's wishes (2026-12-13, not reopened here)

LiteLLM is not to be made reachable; the provider data that is maintained is to be made available. Others have a LiteLLM on another port or at a URL, so the infrastructure of the owner's host must not be touched; it must be generic. OpenCode shall offer OpenCode's own service and every OpenAI-compatible provider; Claude Code every provider that has the interface it needs. He uses his own gateway (LiteLLM) with his own keys (BYOK). **The goal:** a provider defined once is used with its key by the internal agents and by the external ones; a further external runtime later needs only its adapter, not a new provider model. **OpenCode:** the free models run without any provider record, as today; the paid models of OpenCode's own service are available when the user maintains a provider of that kind with a key; that kind is for OpenCode only.

### 2.2 What exists (verified at 4bd270a5)

| Fact | Where |
|---|---|
| A provider is a row: `kind` (`openrouter` or `openai_compatible`), `base_url`, **the name of a secret, never the key**, `allow_http`, a default model; its models are fetched from `/models` or defined by hand, and only an enabled one can be chosen | `models/agents.py` `LlmProvider`, `LlmModel`; `models/enums.py` `ProviderKind`; `agents/providers.py` |
| The key lives in the credential store, encrypted with the application's secret key, and is read when it is used | `credentials/store.py` `SecretStore.put`; `agents/providers.py` `_key` |
| A provider is saved only after a connection test that expects an OpenAI-shaped answer (a minimal completion when there is no `/models`); any address is allowed, `http` needs `allow_http` (ADR-042); the operator switch `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` is for tools only | `agents/providers.py` `_probe`, `check_encryption`; `docs/guides/configuration.md` |
| Internal agents choose a provider by `provider_id` (the agent's, the node's, else the default provider) and a model of it; an execution freezes the provider (id, kind, address, secret **name**, `allow_http`) and reads the key when the node runs | `agents/resolve.py` `pick_provider`, `freeze`; `agents/freeze.py`; `agents/runtime.py` `endpoint_of` |
| Every request to a provider goes through one guarded path: address vetted, connection pinned to the vetted address, no redirect, no proxy; the answer is **read whole** up to a limit, and the one completion call is **not streaming** | `agents/client.py` `request`, `complete` (`"stream": False`); `engine/http_runner.py` `guarded_exchange`, `_exchange` |
| External agents today have their own settings: `ext_provider` (a key of the runtime's table), `ext_secret` (a secret name), `ext_gateway` (a free address); `provider_id` is an internal-only setting and refused with an external runtime; `freeze` gives an external node **no provider** | `agents/runtimes.py` `EXTERNAL_ONLY`, `INTERNAL_ONLY`; `agents/resolve.py` `freeze` (the external branch) |
| The adapters already take "an address and a key": OpenCode `openai-compatible` writes a custom provider into its config (`baseURL`, `apiKey` as `{env:OPENARTIFACT_GATEWAY_KEY}`, the model); Claude Code `anthropic-bearer` sets `ANTHROPIC_BASE_URL` and puts the key in `ANTHROPIC_AUTH_TOKEN`. The key goes to the CLI process only, through the job's stdin | `agents/external/opencode.py` `_gateway_provider`; `claude_code.py` `KEY_OF_PROVIDER`; `engine/external_runner.py` (`base_url=ext_gateway`, `model_key`); `job_script.py` `run_cli` |
| A job runs in its own container started by the runner; agent jobs may join the network `openartifact-agents` (`enable_icc: false`: jobs cannot reach each other, and, measured by the owner on his host on 2026-12-13, **not a container such as `litellm` that is on that network**); the application container is on the project's own network and reaches its providers; no service of the compose file is in the agents network | `deploy/docker-compose.yml` (the `agents` network and its comment); ADR-116 section 11, point 1 (a job cannot reach even the egress proxy with icc off) |
| With the optional profile `egress` the jobs are on an internal network with no address of the host; the one proxy is their only way out, to the hosts of an allow-list; a `name:port` entry opens that port, also at a private address; the jobs get `NO_PROXY=localhost,127.0.0.1,::1` | `deploy/docker-compose.yml` (`agents-egress`); `deploy/README.md`; `runtime/runner.py` `NO_PROXY` and the proxy variables |
| The application mounts the runner's socket volume read-only and connects through it; the runner builds a job's mounts itself from its own settings (the tools volume by name, read-only), never from a request | `deploy/docker-compose.yml` (`runner-socket:/run/openartifact-runner:ro`, `agent-tools`); `runtime/runner.py` `container_definition` (`binds`) |
| The whole HTTP application is behind one access gate (API token, sessions, managed tokens); only `/health`, the sign-in paths and `/static/` are open | `security.py` `AccessGate`, `OPEN_PATHS` |
| **There is no way for a job to call the application.** No callback address, no run-scoped token; a job reports only through the runner's socket (its output). A search of `openartifact/` for run tokens and callbacks found none | `runtime/protocol.py`; search |

### 2.3 What the operator measured and what follows

The owner's LiteLLM is a container the application reaches and a job does not. So the address of a maintained provider, valid where the application stands, is not valid in a job. Handing a job "the provider's address and key" (option D) therefore fails for exactly the case at hand, and where it works (a public provider, a published port) it puts the key in a place the agent can read (ADR-116 section 3, first row) and needs the job's network to reach the provider. A relay in the application has neither problem, but it needs a way for a job to reach the application, and there is none. Section 5.4 makes it without opening the job's network.

### 2.4 Sources read (2026-12-13; section 8 has the addresses)

Claude Code's gateway pages: the endpoints a gateway serves (`/v1/messages`, `/v1/messages/count_tokens` optional, inference posted to `/v1/messages?beta=true`), the headers to forward (`anthropic-version`, `anthropic-beta`, verbatim), the credential in `Authorization` or `x-api-key` by variable, streaming "read event by event", a gateway that buffers stalls the CLI, error bodies to be forwarded unmodified, a best-effort `HEAD /api/hello` that may be rejected, model discovery off by default, and that background work uses the main model when `ANTHROPIC_AUTH_TOKEN` is the credential. LiteLLM's documentation: the proxy serves `/v1/messages` (with `x-api-key` and `anthropic-version`) and the OpenAI paths. OpenCode's documentation of its own service: base `https://opencode.ai/inference`, chat completions at `/openai/v1/chat/completions`, a key sent as `Authorization: Bearer`, free-tier models only from inside OpenCode (other clients get 403), a model list at `/inference/v1/models`.

## 3. Decision drivers

- The goal of 2.1: define a provider once; a new external runtime needs only an adapter.
- **The key stays in the application.** ADR-116 named a model proxy as the goal for it (section 3, first row; section 5).
- **Nothing of the host is touched, no network is opened for it.** The job's network rules (icc off, the egress profile) stay exactly as they are and the relay must work under both.
- Generic: no vendor in the code paths; LiteLLM, a cloud gateway, OpenRouter-like services and OpenCode's service are records.
- Security decides (section 6): a new door from a job into the application must be narrow, authenticated per run and cheap to reason about.
- Single user: a token belongs to a run, not to a person; nothing here has a notion of several people.
- Small increments, each safe alone, each tested without a model.

## 4. Considered options

### 4.1 The way from the job to the model (question 3)

| | A relay in the application, reached over a socket (**recommended**) | B relay on a TCP port reached through the host | C the application joins the jobs' network | D give the job address and key | E a key made for each run at the provider | F a relay in a container of its own |
|---|---|---|---|---|---|---|
| The key stays in the application | yes | yes | yes | **no** | the job holds a short-lived key | the second container holds keys |
| A model server need not be reachable from jobs | yes | yes | yes | **no** | **no** | yes |
| Touches the host (port, firewall, bind) | no | **yes** (a published port on an address the bridge reaches; the owner forbade it) | no | maybe | no | no |
| Works with `enable_icc: false` | yes | yes (host address) | **no** (measured) | needs the provider reachable | needs it too | **no** (measured) |
| Works under the egress profile, no allow-list entry | yes | needs an entry | needs icc on | needs an entry for the provider | same | needs icc on |
| What the job can reach in the application | the relay only | the relay and whatever else listens there | everything the container listens on | n/a | n/a | n/a |
| Generic | yes | yes | yes | yes | **LiteLLM only** (its key API; `operations.md` says "not built") | yes |
| Effort | M | M | S | S | M | L (a second secret holder) |

- **A** is chosen. It is the only option that meets every driver: its transport is a socket, so no address, no port, no network rule is involved.
- **B** was the first idea ("the relay is the one allowed target"). It needs the application's relay port reachable at an address of the Docker host, which is a published port on a non-loopback address or a firewall rule: the host.
- **C** opens the application's whole surface and, with icc on, the other jobs; with icc off it does not work (measured).
- **D** is what card #663 built (an address and a secret name), and stays as "own connection" (4.2). As the way for a maintained provider it fails on the measured case.
- **E** needs the provider's master key in the application and a vendor's key API. Rejected for being specific; the operator may still use it for an own connection (`operations.md`, "a model key with a budget and an expiry").
- **F** is a second holder of keys and, with icc off, unreachable.

### 4.2 Selection, and what happens to the free address and secret (question 1)

- **S1, keep the free address and secret only.** Nothing is maintained twice, but a provider is defined once per agent kind and the key lives in the job. Rejected: it is today and the owner asks for more.
- **S2, `provider_id` and `model` for external agents (recommended),** the free address and secret kept as the choice **own connection**. The settings are those the internal agent has, so node overrides exist already (`provider_id` and `model` are in `OVERRIDABLE`). "Maintained provider" and "own connection" exclude each other (refused with a plain sentence, as everywhere "a setting that does not apply is refused, never ignored").
- **S3, as S2 but the own connection is removed.** One way only and less to explain, but no way for a model server that no record describes, and card #663 was written for exactly the owner's LiteLLM two days ago. It is unreleased (`since: 0.7.0`), so removing it now costs the least it ever will. **Recommendation: keep it** (decision 2).
- The editor shows one choice, *Model source*: *Maintained provider* (provider, then model), *Own connection* (today's three fields), and for OpenCode *OpenCode's free models* (today's keyless provider). The data decides nothing new: `provider_id` set is the first, `ext_provider` of a runtime's table the second.

### 4.3 How a provider states what it offers (question 2)

- **I1, derive it from `kind`.** Simple, but a LiteLLM record is an `openai_compatible` provider and offers a second interface that no kind knows; a vendor kind per gateway is exactly what the owner does not want.
- **I2, the record lists its interfaces (recommended).** One new column, a fixed vocabulary in code, an address for each, the connection test proves each. A kind may fix them (OpenRouter and OpenCode Zen are fixed addresses). A new runtime brings its interface name and its adapter; the provider model does not change.
- **I3, find out at run time.** A run that fails after a clone and a model call to learn the interface is wrong. Rejected.

## 5. Decision

### 5.1 The provider record and its interfaces

- `llm_providers.interfaces` (text, JSON, default `{}`; `ALTER TABLE ... ADD COLUMN`, so no rebuild of the table, which the guard views would block; ADR-042 used `ALTER TABLE` for the same reason). Each entry is `name: {"base_url": ..., "key_header": "bearer" | "x-api-key"}`. The names are a list in code: `openai_chat`, `anthropic_messages`. The entry `openai_chat` is **implied** by `base_url` (as every provider today), so every stored provider keeps working with no data change.
- **Addresses follow each CLI's own habit:** `openai_chat` ends with its `/v1` and the path appended is `/chat/completions` (LiteLLM: `http://litellm:4000/v1`); `anthropic_messages` is the address `ANTHROPIC_BASE_URL` would take, without `/v1`, and the path appended is `/v1/messages` (LiteLLM: `http://litellm:4000`). The editor offers the second as the first without its trailing `/v1`, to be confirmed.
- **The test proves each interface the owner fills in:** for `anthropic_messages` one `POST /v1/messages` with `max_tokens: 1` and the provider's probe model, the same kind of step the test already makes for a provider without `/models`. A failure refuses the save with its reason (a 401 says to try the other `key_header`).
- A **runtime declares its interface** in one table (`agents/runtimes.py`): `internal` and `opencode`: `openai_chat`; `claude_code`: `anthropic_messages`. `runtime_problems` says, in plain words, when the provider chosen does not offer it ("Claude Code speaks the Anthropic Messages interface, which the provider LiteLLM does not offer: add it to the provider"). A later runtime (one that speaks the OpenAI Responses interface) adds a name and a table row.
- **Kinds that fix their interfaces:** `openrouter` keeps its fixed address and `openai_chat`; the kind of section 5.5 fixes its own. Nothing else is claimed about a kind.

### 5.2 Selection by an external agent

- `provider_id` and `model` are valid with an external runtime and refused together with `ext_provider`, `ext_secret` or `ext_gateway` (and the other way round). The fallback settings (ADR-173) stay internal. `provider_id` leaves `INTERNAL_ONLY` and is checked by the runtime's interface instead.
- `freeze` resolves the provider for an external node as it does for an internal one (the node's, else the agent's), **without** the default provider: an external run spends money in a coding loop and must be chosen. It freezes the provider with its interfaces and the interface the runtime needs. The model must be enabled for the provider (the rule of internal agents).
- The model name is the provider's `model_id` as listed (it may contain slashes). It goes into the CLI unchanged: OpenCode `custom-gateway/<model_id>`, Claude Code `--model <model_id>`.
- The step's data names the provider and the interface, never a key or a token. The dry run says "through the provider NAME (model M) by the relay" and does nothing else (ADR-116 update, decision 3 holds for the new settings).

### 5.3 The relay

**One owner module** (`openartifact/relay/tokens.py`, in the manner of ADR-136), memory only, in the one process of the data directory (ADR-094): `open(...)` at the start of an external node, `close(...)` in the `finally` where the branch holder is released (`engine/external_runner.py`), so a stop, a cancel, a failure and a restart all end it. A token is `oar_` and 256 bits of randomness; only its SHA-256 is kept as the lookup key. The record holds: execution and node, the frozen provider (id, name, kind, `allow_http`), the interface, the upstream address and `key_header`, **the provider's key (read once at the start, kept in memory for the run, registered with `masked_in_logs`)**, the chosen model, the deadline, and the counters.

**Endpoints** (matched on the path alone, the query is rebuilt):

| Interface of the token | Request | What the relay does |
|---|---|---|
| `openai_chat` | `POST /v1/chat/completions` | forwards to `<base>/chat/completions`, stream or not |
| `openai_chat` | `GET /v1/models` | answers itself, one entry: the model of the run (the provider's own list is never shown) |
| `anthropic_messages` | `POST /v1/messages` (the query `beta=true` is kept, no other) | forwards to `<base>/v1/messages` |
| `anthropic_messages` | `POST /v1/messages/count_tokens` | forwards; the CLI treats a failure as "estimate instead" |
| any | everything else (`HEAD /api/hello`, `/v1/models` of the Anthropic form, any other path, any other method) | 404 |

A token for one interface is refused (403) on the other's paths. **What the relay does with a request:** reads the body (at most 32 MiB, the size of the runner's request, ADR-178; `Content-Encoding` is refused with 415), checks that it is JSON with `model` equal to the model of the run (else 400 with a sentence naming both), then forwards **the bytes as they came**. It rewrites nothing. The headers sent upstream are a fixed list: `content-type`, `accept`, `anthropic-version` and `anthropic-beta` (verbatim, as Claude Code's page asks), `x-opencode-session` and `x-claude-code-session-id` (so a gateway can keep its prompt cache); the credential of the CLI is dropped and the provider's key is put in the header the interface says; `Accept-Encoding: identity`; no cookie, no forwarded address. **The upstream address is the stored base plus a fixed path: the agent chooses neither host nor path.** It goes through the same vetted and pinned connection as every provider call (new `guarded_stream` beside `guarded_exchange`, same checks, chunks handed on instead of read whole), so the relay cannot reach more than an internal agent can (ADR-042).

**Streaming.** The response is passed chunk by chunk with no buffer; its status and `content-type` are the provider's, and `retry-after`, `x-should-retry`, `request-id` and the `anthropic-ratelimit-*` headers are passed (Claude Code reads them to decide on retries); error bodies are passed unmodified except that the provider's key, if the body contains it, is masked. If the provider cannot be reached the relay answers 502, or 504 on a timeout, with a short body in the error shape of the interface. If the CLI goes away the upstream request is closed.

**Limits** (defaults are estimates to be measured in increments 2 and 4; operator settings `OPENARTIFACT_RELAY_*`, documented in the configuration guide): the token's life is the job's time limit plus 120 s; 4 requests in flight for a token and 16 for the relay; 120 requests a minute and 5,000 for a run (429 with `retry-after` in whole seconds, then 403 when the run's count is used up); 256 MiB of response for a run; a pause of more than 120 s between two chunks ends a request (a stream's pings count); 10 s to connect. A token that is refused 20 times (an unknown path, a wrong interface, a wrong model) is revoked: a loop of refusals is not a CLI.

**Logging and what is kept.** One line for each request at INFO, with the first 8 characters of the execution and node ids, the provider's name, the interface, the model, the status, the milliseconds and the bytes in and out; never a body, a header, a key or a token. The counters (requests, refused, bytes in and out) go into the step's `detail.relay`. A refusal is a security event `relay.refused` (the reason, never the token) at most once a minute for a token. Nothing of a conversation is stored by the relay.

### 5.4 The way into the job

- **The listener.** A second small ASGI application with only the relay's routes (its own routes and no access gate, because it has no API: only a valid run token passes), served by uvicorn on a **Unix socket** `OPENARTIFACT_RELAY_SOCKET` (default in the image `/run/openartifact-relay/relay.sock`, connectable by any user, because a job's user is random) inside the one process, started and stopped with the application (a spike in increment 2 shows how to run a second `uvicorn.Server` in the application's loop; `cli.py` starts one today). No path of the main application is on it: `/api`, `/mcp`, the pages, the events are not reachable from a job.
- **The volume.** `deploy/docker-compose.yml` gets one named volume `relay-socket`, mounted read-write in the application at that directory and **named by the runner** (`OPENARTIFACT_RUNNER_RELAY_VOLUME`, like `OPENARTIFACT_RUNNER_TOOLS_VOLUME`) as a read-only bind in **agent jobs that ask for it**. The runner adds the bind only for the kind `agent` and only when the request has the new flag `relay` (validated like `network`: refused otherwise, with a reason). A request carries a flag, never a path. That a socket can be used through a read-only mount is the way the application already reaches the runner (`runner-socket:...:ro`). No port, no network rule and no host path is involved.
- **The bridge in the job.** The constant job program (`job_script.py`) starts, when its order has a `relay` block, a small thread that listens on `127.0.0.1:<port>` (one constant port in `agents/external/adapter.py`) and copies bytes both ways between each connection and the socket. It understands no HTTP, so a stream is a stream; it exists before the CLI starts and ends with the job. `NO_PROXY` already lists `127.0.0.1`, so under the egress profile the CLI's call to the bridge does not go to the proxy.
- **What the CLI gets** (adapters, a few lines each): OpenCode, `baseURL` `http://127.0.0.1:<port>/v1` and the token as `OPENARTIFACT_GATEWAY_KEY`, the custom provider of `opencode.py` otherwise as today; Claude Code, `ANTHROPIC_BASE_URL=http://127.0.0.1:<port>` and the token in `ANTHROPIC_AUTH_TOKEN` (with it, background work uses the main model; `ANTHROPIC_DEFAULT_HAIKU_MODEL` is set to the same model, a variable Claude Code's pages name). The token travels the way the model key does (the job's stdin, then only the CLI process's environment). Masking and the secret list of the run are the existing ones: the token is the run's `model_key`.
- **Both network modes work with no change:** the job's network stays as it is today; what a run still needs from it is git and the CLI's own start-up requests, no longer the model, which leaves the job on the socket. A later, separate step (increment 8) can give a run that has no repository no network at all.

### 5.5 OpenCode's free models, and OpenCode's own service

- **Free models:** unchanged. `ext_provider = opencode` with a free model needs no record and no key (`runtimes.is_keyless`); they are called by OpenCode itself, which is also the only client the service lets use them.
- **The kind `opencode_zen`** (name shown *OpenCode Zen*, the owner's name for it; the documentation page at `/docs/zen/` is titled "Console models"): a fixed address `https://opencode.ai/inference` like OpenRouter's, a key required (the name of a secret), one interface, `openai_chat` at `https://opencode.ai/inference/openai/v1`. The service also offers Anthropic Messages and OpenAI Responses and translates between them for text models (its documentation); **by the owner's decision this kind is for OpenCode only**, so only `openai_chat` is declared, and Claude Code is refused by the interface rule with no further mechanism. The model list is read from the service's own list (`GET /inference/v1/models`, public; the same list answers at `/inference/openai/v1/models`, tried 2026-12-13, 200, 128 entries) and **kept only for chat models that have a price**: the list holds embeddings, images, video and speech, and the free-tier chat models (price 0) answer 403 to any client but OpenCode, so they stay with the keyless provider. OpenCode reaches it through the relay like any provider, so its key stays in the application. *Use by internal agents or by Claude Code: not planned, not designed and not tested.*
- The connection test of this kind cannot prove the key without a call; it sends one minimal completion to a chosen model, as a provider without `/models` does today. Whether the service has a free key check is not known.

### 5.6 What does not change

The runner's job kinds, the image, the tools volume, the egress profile and its allow-list, the git token rules, the branch settings of ADR-183, the weighted quota and the queue, the internal agents' use of a provider, the handling of `provider_id` of an internal agent, and a run with an own connection or a free OpenCode model, which is today's run to the letter.

## 6. Security

Decisive, so first against the two records it touches. ADR-116 section 3 says the model key is readable by the CLI and all its tools and names "a model proxy, the key not in the job" as the goal; section 5 limits the use to trusted repositories "until a network filter or a model proxy exists". ADR-113 G2 says code gets no access to the application's database, credential store, secrets, processes or internal services. The relay is the model proxy of section 3, and it is a deliberate new door from a job into the application, so the door is made as narrow as it can be.

### 6.1 What holds, and by which mechanism

| # | Guarantee | Mechanism |
|---|---|---|
| R1 | A maintained provider's key never enters a job | the job's order carries the run token only; the key is read in the application and sent only to the provider's address; both are masked |
| R2 | A token is worth one run, one provider, one interface, one model, model endpoints only | the record of 5.3; every request is checked against it |
| R3 | A job reaches nothing of the application but the relay | the socket serves a second ASGI application with these routes only; no access gate, no API, no database in the request path |
| R4 | The agent chooses neither host nor path upstream | stored base plus a fixed path; no redirect; the guarded path of ADR-042 |
| R5 | The relay opens nothing of the job's network | no port, no network rule; icc and the egress profile unchanged |
| R6 | A run's end ends its access | `close()` in the `finally`, deadline, a stop or a restart; open upstream requests are cancelled |
| R7 | The application is protected from a run | request, stream, rate, count, size and idle limits; refusals revoke |
| R8 | No content and no secret in a log | 5.3; `masked_in_logs` for the token and the key during the run |

### 6.2 What a compromised CLI can try

| Attempt | Result |
|---|---|
| Call another path (`/v1/models` of the other form, the provider's management paths such as LiteLLM's key or user endpoints, `//`, `..`, an absolute URL) | 404: an exact table of three paths and one method each; the provider's other endpoints are not reachable, which they are with a key in the job |
| Name another model, on the other interface | 400 for the model, 403 for the interface |
| Send a body of 1 GiB, many parallel streams, a slow body | 413; the in-flight and rate limits; the idle limit; the token is revoked after 20 refusals |
| Guess a token | 256 bits; a wrong token is a 401, and refusals are rate-limited for the relay as a whole |
| Smuggle a request or a header into the upstream call | the bridge is a byte pipe and parses nothing; uvicorn parses the request; only a fixed list of header names is sent and values with line breaks are refused |
| Use the relay after the run | the token is gone and the socket is not in any other container |
| Spend on the model chosen for the run | **possible, within the limits above** (as with the key in the job today, but bounded by the run) |
| Learn the provider's key | not in the job; the relay masks it in error bodies |
| Reach the application's UI or API through the socket | the socket serves the relay only |

### 6.3 What a stolen token is worth

Sent out of the job it is worth nothing: the only listener that accepts it is a socket that exists inside agent jobs of this host. Inside the job it is worth the run's remaining budget on one model of one provider, through three paths. Compared with today (the real key in the job, usable from anywhere until its own budget or expiry), the damage a leak can do is smaller in place, in time and in kind; a key with a budget and an expiry (`operations.md`) is still the advice for an own connection.

### 6.4 What does not change, and what is stated more precisely

- **ADR-116 section 4, properties 1 to 4, are untouched.** The relay does not close the host to a job or the internet; with the egress profile the allow-list no longer needs the provider's host for a maintained provider, so the list gets shorter.
- **ADR-116 section 5 stays: trusted repositories only.** The relay takes the key out of the job; it does not stop an agent that reads a hostile text from sending what it can read in the repository to a listed host or to the git host. Revisit with evidence after the use.
- **ADR-113, G2:** the relay is a new door by design; R3, R4 and the table above are its limits, and a test per row (section 9) is the acceptance.

## 7. Failure and leftovers

| Case | What happens |
|---|---|
| No relay socket (the volume or the setting is missing) | the node fails before any job starts: "The relay is not available: ..." (error kind `unavailable`); an own connection is unaffected |
| The provider is down or answers 5xx, 429 | passed on as it came; the CLI's own retry rules apply (it reads `retry-after`) |
| The token's deadline passes while the CLI is working | 401 in the interface's error shape; the job's own time limit ends the run |
| The application restarts | runs end "Interrupted by restart" (as today); tokens, keys in memory and the socket are gone and made again at the start (a stale socket file is removed first) |
| The user stops a run | the token is revoked and the upstream calls cancelled before the job is killed |
| The key's secret is deleted or changed after the start | the run goes on with what it read; the next start fails with the secret's name |
| The model is switched off, or the provider's address changes, during a run | the run is frozen with what it started with (the rule of internal agents); the next start sees the change |
| The CLI sends a second model name (a helper model for a title, say) | the relay refuses it (400) and the sentence names it; Claude Code's helper model is pinned by `ANTHROPIC_DEFAULT_HAIKU_MODEL`; OpenCode's behaviour here is a risk of section 11 |
| A provider's response is larger than the run's budget | the stream is ended; the CLI sees a dropped connection and reports it |

## 8. Sources (read on 2026-12-13)

- Claude Code, LLM gateway: https://code.claude.com/docs/en/llm-gateway, https://code.claude.com/docs/en/llm-gateway-connect and https://code.claude.com/docs/en/llm-gateway-protocol. Endpoints, headers, `ANTHROPIC_AUTH_TOKEN` against `ANTHROPIC_API_KEY` ("if you weren't told which kind, use `ANTHROPIC_AUTH_TOKEN`"), streaming, response headers, the `HEAD /api/hello` probe, model discovery off by default, the model for background tasks. *Taken:* the relay's endpoint list, pass-through of `anthropic-*` headers, unbuffered streams, unmodified error bodies, the bearer variable.
- OpenCode, custom provider: https://opencode.ai/docs/providers/ (the V1 form is what the adapter writes; ADR-116's update of the same day has the reading). Fetched again, **not re-read in full**; the adapter and its tests are the evidence.
- OpenCode's own service (Zen in the owner's words; the documentation's title is "Console"): https://opencode.ai/docs/zen/ (models and endpoints), https://opencode.ai/docs/console/harnesses/ (base URLs `https://opencode.ai/inference`, paths `/openai/v1/chat/completions`, `/openai/v1/responses`, `/anthropic/v1/messages`; "free-tier chat models are only available from within OpenCode ... other harnesses receive HTTP 403"), https://opencode.ai/docs/console/api/inference/ (`Authorization: Bearer`). The page for Claude Code (https://opencode.ai/docs/console/harnesses/claude-code/) was read and is **not used**, by decision. Tried: `GET https://opencode.ai/inference/v1/models` and `.../inference/openai/v1/models`, both 200 with an OpenAI-shaped list (`{"object":"list","data":[...]}`) of 128 entries, 84 of type `chat`; the free ones carry a price of 0.
- LiteLLM: https://docs.litellm.ai/docs/anthropic_unified (`POST /v1/messages` on the proxy with `x-api-key` and `anthropic-version`; token counting listed) and https://docs.litellm.ai/docs/proxy/user_keys (the proxy is OpenAI-compatible, `/chat/completions`). Not tried against a running LiteLLM.

## 9. Increments

No increment is begun. Sizes are estimates (S about 150 lines with tests, M about 500). The next free migration number is taken at the time; the next one in this tree would be 0112.

| # | Increment | Touches | Tests | Size | Useful or safe alone because |
|---|---|---|---|---|---|
| 1 | **Interfaces of a provider.** The column, the vocabulary, the editor field, the test step for `anthropic_messages`, `ProviderInfo` and `frozen` | `models/agents.py`, `alembic/versions/<next>_provider_interfaces.py`, `agents/schemas.py`, `agents/providers.py`, `agents/client.py` (`probe_messages`), `agents/resolve.py`, `static/js/agents/providers-page.js`, `i18n/locales/de.json`, handbook `llm-providers-setup` | `tests/test_providers_api.py`, `tests/test_provider_migration.py` (with the views installed), a JS test of the editor | S | The owner records that his LiteLLM offers the second interface and sees it proved; nothing else changes |
| 2 | **The relay.** Tokens, the guarded stream, the ASGI application, the socket server, the settings, the log lines and counters | `openartifact/relay/` (`tokens.py`, `forward.py`, `app.py`, `server.py`), `engine/http_runner.py` (`guarded_stream`), `config.py`, `app.py` (start and stop), `docs/guides/configuration.md` | `tests/test_relay_tokens.py`, `tests/test_relay_app.py` (an in-process stand-in provider with SSE, as `tests/sandbox/model_mock.py`), `tests/test_relay_limits.py`, `tests/test_http_runner_stream.py`, one test per row of 6.2 | M | Off unless `OPENARTIFACT_RELAY_SOCKET` is set; nothing calls it |
| 3 | **The way into the job.** The `relay` flag, the runner's bind, the bridge, the volume | `runtime/protocol.py`, `runtime/policy.py`, `runtime/runner.py` (`RunnerSettings`, `container_definition`, `check`), `agents/external/job_script.py` (`check_order`, the bridge), `agents/external/adapter.py` (`RELAY_PORT`, `AgentTask`), `deploy/docker-compose.yml`, `deploy/.env.example`, `deploy/README.md` | `tests/test_runtime.py`, `tests/test_external_job_script.py` (the bridge against a Unix stand-in: a stream, half-close, many connections), `tests/sandbox/test_agent_jobs.py` (a real container reaches the socket; slow, before a push only) | M | Off unless asked; a runner without the setting refuses the flag |
| 4 | **OpenCode through a maintained provider.** `provider_id` for external runtimes, the interface table, `freeze`, the token at the node's start and its close, the OpenCode config, the editor's *Model source*, the dry run, the handbook | `agents/runtimes.py`, `agents/resolve.py`, `agents/schemas.py`, `engine/external_runner.py`, `agents/external/opencode.py`, `graph/nodes/agent.yaml`, `static/js/agents/`, `i18n/locales/de.json`, handbook `agents-external-gateway` | `tests/test_agent_runtimes.py`, `tests/test_external_node.py`, `tests/test_external_opencode.py`, `tests/test_runtime_agent.py`, an end-to-end test with the stand-in runner and a stand-in provider (key never in the job) | M | **The first working run with the maintained LiteLLM provider.** Needs 2 and 3 (the openai interface is implied, so 1 is not needed) |
| 5 | **Claude Code through a maintained provider.** The Anthropic paths of the relay, `?beta=true`, the headers, the adapter's variables | `relay/app.py`, `relay/forward.py`, `agents/external/claude_code.py`, `agents/runtimes.py` | `tests/test_external_adapter.py`, `tests/test_relay_app.py` (with a Claude Code stand-in; `tests/sandbox/model_mock.py` already stands in for the Messages API) | S | Claude Code on the same record. Needs 1 and 4 |
| 6 | **The kind OpenCode Zen.** The kind, the fixed address and interface, the list filter (chat, priced) | `models/enums.py`, `agents/client.py`, `agents/providers.py`, the editor, handbook `llm-providers-setup` | `tests/test_providers_api.py`, a new `tests/test_provider_zen.py` with a trimmed copy of the list of 2026-12-13 | S | The paid models of the service for OpenCode, the key kept in the application. Needs 4 |
| 7 | **Visibility and the documents.** `detail.relay`, the security event, the handbook, the security guide (5c, 5e), arc42 8.5, the ADR-116 and ADR-037 amendments on acceptance | `engine/external_runner.py`, `security_events.py`, `docs/` | `tests/test_external_node.py`, `tests/test_security_events.py` | S | The owner sees what a run used |
| 8 | **A run with no repository gets no network.** Only after a try: both CLIs ask for hosts at their start (OpenCode asked `models.opencode.ai` and the npm registry, ADR-116 section 11) | the adapters' `network` flag | the sandbox tests | S | Closes the last open door for runs that need no git |

Later, only on request: a kind `anthropic` (the Anthropic API with a key, the Messages interface only) and an interface `openai_responses` for a runtime that needs it; both are a row and an adapter, no change of the model of 5.1.

## 10. Decisions that are the owner's

1. **Maintained providers reach a job only through the relay; their key never goes into a job.** Recommended (section 6). *Alternative:* also allow "hand the job the provider's address and key", which fails for a model server a job cannot reach and puts the key where the agent can read it.
2. **The free address and secret of card #663 stay as "own connection", or are removed before 0.7.0.** Recommended: keep (4.2); it is the way for a model server that has no record. *Alternative:* remove it now (unreleased): one way only; no way for a server no record describes.
3. **One change of the deployment:** a named volume `relay-socket` and one setting of the runner in `deploy/docker-compose.yml`, so that the application and the runner are recreated once. The host's networks, ports, firewall and the owner's LiteLLM are not touched. Recommended.
4. **OpenCode's own service as a provider kind, for OpenCode only,** with an API key, its free models staying keyless in OpenCode. Recommended (5.5).

## 11. Consequences and known limits

- **Easier:** one place for a provider and its key, for every kind of agent; a new external runtime is an adapter and an interface name; a provider on any address works with no network change; an egress allow-list with no model server in it; a leak of the run's credential is bounded by the run.
- **Harder:** a second listener and a bridge are new code that must be right (increments 2 and 3 carry most of the tests); the relay is part of the application's availability for external runs; each run asks for a token and a key read at its start.
- **Honest limits:** the relay does not make a hostile repository safe (6.4); an own connection keeps the key in the job; a stream of the provider that stalls ends at the idle limit; the relay forwards what the CLI sends and so inherits what a provider's translation does to it (Claude Code behind a non-Claude model is unsupported by Anthropic, as the handbook says); the limits' numbers are estimates.
- **Not verified** (as of 2026-12-14; the notes below say what the build has verified since the record was written): a run against a real LiteLLM; a run of a real CLI through the real relay, the real bridge and a real provider in one go (the relay and the bridge are tested with stand-in CLIs, and Claude Code 2.1.346 was tried against a stand-in provider on the bridge's port, but the real OpenCode was not run through the relay); whether OpenCode sends a second model name although its `small_model` is set to the run's model; how the service's translation behaves with tools (OpenAI chat for a model whose own interface is another); whether the service has a free key check, and a real key of the service; how LiteLLM counts the relay's requests against a budget; the rights of the service's key. No docker, port 2909, board or host was used for the record itself; the build's real container test is named in the notes.
- **Not planned:** use of the OpenCode Zen kind by internal agents or by Claude Code; a per-person budget; a relay for tools or for other HTTP; a relay that rewrites a request; storing a conversation.

## Notes from the build (2026-12-14)

What the first seven increments established. They add to the record and change neither its decision nor its status; the sections above stay as they were written (only the list of what is not verified, in section 11, lost what the build has verified), and where a note differs from a number or a name there, the note says what was built. The amendments of ADR-116 and ADR-037 are written when the ADR is accepted.

1. **A second uvicorn server in the application's loop needs two things** (`relay/server.py`, the test `tests/test_relay_server.py::test_the_signals_of_the_process_stay_with_the_main_server` and `test_the_relay_runs_inside_the_real_main_server_and_both_stop_together`). `uvicorn.Server.serve` takes over SIGINT and SIGTERM for as long as it runs and puts the old handlers back afterwards; a second server in the same process would take them from the main one, which would then never be told to stop (tried: with the default the handlers of the main server are replaced while the relay runs). So the relay's server is a subclass whose `capture_signals` does nothing, and the socket is made by the relay itself (a stale file of an earlier start is replaced, a file that is no socket and a socket another process serves are refused, mode 0666) and handed to uvicorn through `serve(sockets=[...])`. The server has no lifespan, no websockets, no proxy headers and no access log of its own (the relay writes its one line); a failure to start is an error naming `OPENARTIFACT_RELAY_SOCKET`, never a `sys.exit` inside a task, and the application then starts without a relay (section 7).
2. **A connection has a header deadline.** uvicorn times a connection out only after an answer, and any byte cancels its timer, so a connection that sends nothing, or its headers one byte at a time, stays open for ever; a job could use up the application's file descriptors that way. The relay's protocol class arms a timer of `timeout_keep_alive` seconds (5) when a connection is made and after each answer, and cancels it only when the headers of a request are complete (`test_a_connection_that_never_completes_its_headers_is_closed`, `test_a_connection_that_sends_its_request_in_time_is_served_whatever_the_timer`). The idle limit of 5.3 is a different thing: it is the silence between two chunks of a request already in progress.
3. **Unknown tokens have a limit for the relay as a whole.** Section 6.2 says that refusals of a guessed token are rate-limited for the relay as a whole. It is the setting `OPENARTIFACT_RELAY_UNKNOWN_TOKENS_PER_MINUTE` (default 120): a request with a token the relay does not know is answered 401, more than that a minute are turned away with 429, and a run with a valid token is not held up by it. [Configuration](../../guides/configuration.md#relay-of-model-calls) has every `OPENARTIFACT_RELAY_*` setting, with the runner's `OPENARTIFACT_RUNNER_RELAY_VOLUME`.
4. **Claude Code names more than one model, so every model variable is set to the run's model** (`agents/external/claude_code.py`, `MODEL_VARIABLES`). Section 5.4 names `ANTHROPIC_DEFAULT_HAIKU_MODEL`. Tried on 2026-12-14 with Claude Code 2.1.346 against a stand-in of the Messages API: a subagent asked for `claude-haiku-5-5`, which the relay refuses with a 400. The adapter now sets `ANTHROPIC_DEFAULT_FABLE_MODEL`, `_OPUS_MODEL`, `_SONNET_MODEL`, `_HAIKU_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL` to the model of the run and `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, and the same run then asked for the model of the run. With `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` there was no `HEAD /api/hello`. The token is the bearer credential (`ANTHROPIC_AUTH_TOKEN`); `ANTHROPIC_API_KEY` is not set.
5. **OpenCode gets `small_model` set to the run's model** (`agents/external/opencode.py`). OpenCode's documentation (read 2026-12-14) says that without it OpenCode uses a cheaper model of the provider for light tasks such as a title, "otherwise it falls back to your main model"; the provider of a run lists one model, but the choice is no longer left to that default. Whether the real OpenCode then never sends a second name is still not verified (section 11).
6. **A job reaches the socket through a read-only named volume.** A real container test passed (`tests/sandbox/test_agent_jobs.py`, `test_a_job_reaches_the_socket_in_the_named_volume_through_the_read_only_mount_and_the_bridge`, with its three companions): the real runner, Docker, the named volume mounted read-only, the job script with its bridge and a random user id; only the relay itself was a stand-in, a small server in a container that makes the socket in the volume. A job that does not ask for the relay does not see the volume, a runner without the volume refuses a job that asks, and a volume with no socket in it ends the job before the CLI with a sentence. The sandbox tests are slow and run before a push, not in every run.
7. **What a step shows** (increment 7). `detail.relay` holds `requests` (the calls the relay let in), `refused`, `bytes_in` and `bytes_out`, numbers only, read from the owner of the tokens when the token closes, which is when the node ends; the provider's id, name and interface were already in `data.provider` and `detail.provider`. A run that never opened a token (an own connection, a free OpenCode model, a relay that is off) has no `relay` key. **A stop of a run writes no step for the node it cancelled**, so the counters of a stopped run are in the log lines of its requests only (the token still ends, which a test proves); this is a limit of the engine, not of the relay. Documents: the handbook page `agents-external-gateway` (a section on the relay and on what a step shows), the security guide (5c to 5e), the configuration guide, and arc42 5.3 and 8.5.
