# ADR-138: An agent job gets 2048 MiB of memory at least, and OpenCode is told its heap

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/runtime/policy.py` (`PROFILES["external_agent"].floor_memory_mb`), `openartifact/runtime/runner.py` (`Runner.start`, the warning of a low ceiling), `openartifact/agents/external/opencode.py` (`HEAP_SIZE_BYTES`), `openartifact/agents/external/adapter.py` (`OUT_OF_MEMORY`), `deploy/docker-compose.yml` (`OPENARTIFACT_RUNNER_MEMORY_MAX_MB`), `tests/test_runtime_agent.py`, `tests/test_external_opencode.py`, `tests/test_external_adapter.py`  
**Affected chapters:** [deploy/README.md](../../../deploy/README.md), [configuration](../../guides/configuration.md), [operations](../../guides/operations.md)

This refines the memory limit of [ADR-113](113-execution-runtime-with-a-container-per-job.md) for the job kind of
[ADR-116](116-external-coding-agents-through-the-runner.md). Neither ADR is changed.

## 1. Context

The job test of an unreachable model server failed in a nightly run: OpenCode 1.19.6 had been killed after 73 s by the memory
limit of its job (`OOMKilled`, exit status -9) while it retried a refused connection. The result said "The job ran out of memory"
and nothing else; the same test passed in other runs. A real agent run whose model server is unreachable can end the same way.

What limited an agent job: the profile `external_agent` had a floor of 1536 MiB (`max(operator limit, floor)`, the operator's
`OPENARTIFACT_CODE_MEMORY_LIMIT_MB` defaults to 512), and the runner lowers it to its ceiling (`OPENARTIFACT_RUNNER_MEMORY_MAX_MB`,
default 2048). The job's tmpfs `/job` and `/tmp` (256 MiB each) count against it. There is no swap.

## 2. Measurements

Taken in the job containers themselves (the cgroup of the container, `memory.peak` and `memory.current` every second), with the
tests' own images and runner: the agent image, a random user id, a read-only root, `HOME=/job`, OpenCode 1.19.6, an open network
with a stand-in of the model server. "Unreachable" is the test `test_a_model_server_that_cannot_be_reached_is_an_error_event_and_an_error_result`.

| Case | Limit | Runs | Peak (MiB) |
|------|-------|------|------------|
| unreachable, as it was | 1536 | 5 | 1366, 1210, 1367, 1370, 1403 (79 to 91 % of the limit) |
| unreachable, as it was | 2048 | 4 | 1173, 1217, 1236, and **2047: killed after 108 s** |
| unreachable, as it was | 4096 | 2 | 1753, 1847 |
| reachable, answers "pong" (4 s) | 1536 | 1 | 371 |
| reachable, 14 turns, a tool output of 50 KB in each (the stand-in answers at once) | 1536 | 1 | 1414 (92 %) |
| the same, heap not limited | 2048 | 1 | 1862 (91 %) |
| unreachable, **heap hint of 1 GiB** | 1536 / 2048 | 2 + 6 | 1087, 1097; 1059 to 1218 |
| unreachable, heap hint, the whole test | 2048 | 10 | 1163 to 1239 (61 % at most), all ten green |
| the 14-turn run, heap hint of 1 GiB | 2048 | 3 | 1208, 1272, 1329 |

What they show:

- **The start is already near the limit.** Within 30 s the CLI is at 1.0 to 1.3 GiB: about 0.2 GiB of that is its own dependencies,
  which it installs into `/job` (the tmpfs: `.npm/_cacache` 122 MiB, `.config/opencode/node_modules` 63 MiB; a run that ends in a few
  seconds has 7 MiB there), the rest is the heap of one process. With a limit of 1536 MiB there was 8 to 20 % room.
- **Consumption does not grow with the retries by itself, but the heap is elastic.** In most runs the memory rises and falls in a
  sawtooth (garbage collection) between 0.9 and 1.4 GiB. In one run of four at 2048 MiB it rose steadily to the limit (rising 7 MiB a
  second at the end) and the sandbox killed the process. A larger limit gives higher peaks (1.75 to 1.85 GiB at 4096 MiB): OpenCode is a
  Bun program, whose engine sizes its heap by the memory of the host and not by the limit of the container. Raising the limit alone
  moves the kill; it does not remove it.
- **A normal run comes near the limit too.** A run of 14 turns with large tool outputs reached 92 % of 1536 MiB and 91 % of 2048 MiB.
  A short answer needs 0.4 GiB.

## 3. Decision

1. **The floor of an agent job's memory is 2048 MiB** (it was 1536). It is the runner's default ceiling, so with the default nothing cuts it (a lower ceiling does, see the update below); compose now
   passes `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` on, so an operator who raises `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` can raise the ceiling.
   A host that runs agents must plan `OPENARTIFACT_RUNNER_MAX_PARALLEL` jobs of 2048 MiB.
2. **OpenCode is told its heap**: the adapter sets `BUN_JSC_forceRAMSize` to 1 GiB, half of the floor, in the CLI's environment. With
   it the peaks stayed at 1.05 to 1.34 GiB in every measured run of the unreachable server and of the long run.
3. **A job that the sandbox stopped for its memory says so**: both adapters give the reason "The job ran out of memory and was
   stopped: the agent used more than its memory limit" and name `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` and
   `OPENARTIFACT_RUNNER_MEMORY_MAX_MB`. The error kind stays `no_result` (a node error of kind `script_failed`).
   Before, the user saw only "The job ran out of memory".

The test of the unreachable server is not changed.

## 4. Consequences

- A job takes 2048 MiB of the host instead of 1536 while it runs (four in parallel: 8 GiB). The measured peak is 61 % of it.
- **The heap hint costs time where the CLI is busy with the processor.** The 14-turn run, in which the stand-in answers at once and
  the CLI is the only load, took 85 s without the hint and 152 s with it (hints of 1.25 GiB: 137 s, peak 1.6 GiB; of 1.5 GiB: 87 s, peak
  1.66 GiB). A real run waits for the model for most of its time. The unreachable server needs 115 to 190 s to give its one error,
  with or without the hint (the test allows 300 s).
- The hint is specific to Bun programs and to this version of OpenCode. A new version is measured again with the test of the
  unreachable server and the sampler of the memory (the numbers above), before its pin is raised.
- Claude Code was not measured and is not changed except for the clearer reason.
- Not decided here: a smaller npm cache or another place for OpenCode's dependencies (they take 190 MiB of the job's tmpfs, which is 74 %
  of its size of 256 MiB), and a limit of the operator that is set per node.

## Update (2026-12-06): the ceiling of the runner wins over the floor, and the runner says so

The floor is a floor of the application's request; the runner's ceiling still has the last word (`min(request, OPENARTIFACT_RUNNER_MEMORY_MAX_MB)`,
because it protects the host). An operator who sets the ceiling below 2048 MiB therefore gives an agent job less than this decision promises,
and the job may be stopped for its memory. This is no change of the decision; it is made visible:

- **The runner warns at its start** (`Runner.start`) when its ceiling is below the largest floor of any profile (2048 MiB now). The one warning
  names `OPENARTIFACT_RUNNER_MEMORY_MAX_MB` and `OPENARTIFACT_CODE_MEMORY_LIMIT_MB` and says that such a job gets only the ceiling. With the
  default ceiling there is no warning. The ceiling is still not raised for the operator.
- [deploy/README.md](../../../deploy/README.md) says that the ceiling cuts what an agent job gets, to set it to 2048 or more, and that four agent jobs
  at the same time need 8 GiB on the host.
