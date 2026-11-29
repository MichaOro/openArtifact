"""The execution runtime (ADR-113): where the code of Execute Command, the Execute Command Tool and a future Code Node runs.

* :mod:`~openartifact.runtime.policy` decides what one job may do (``policy_for``), for every kind of node alike.
* :mod:`~openartifact.runtime.protocol` is the job and its outcome, as the application and the runner exchange them.
* :mod:`~openartifact.runtime.sandbox` runs a job in a container of its own, through the runner (the default).
* :mod:`~openartifact.runtime.local` runs it as a child of the application: no isolation, for development only.
* :mod:`~openartifact.runtime.runner` is the runner service; :mod:`~openartifact.runtime.job_entry` starts the code inside the
  job's container.

This package does not import the engine; the engine interprets an outcome (``engine/code_runner.py``).
"""
