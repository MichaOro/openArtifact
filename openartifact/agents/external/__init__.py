"""External coding agents (ADR-116): a CLI such as Claude Code, run in a job of the runner.

* :mod:`~openartifact.agents.external.adapter`: what an adapter is (:class:`CliAdapter`) and the small result every adapter returns.
* :mod:`~openartifact.agents.external.claude_code`: the first adapter, ``claude -p`` with ``--output-format stream-json``.
* :mod:`~openartifact.agents.external.job_script`: the program the job runs; a constant of the application, never user code.
* :mod:`~openartifact.agents.external.service`: runs an adapter's job through the runtime, installs a CLI, reports the tools.

No plugin system: a second CLI (OpenCode) is a second module with the same two methods.
"""
