"""The sandbox runtime (ADR-113): the application's side of the runner. One job, one connection, one answer.

Nothing the runner says is trusted beyond its shape: the answer is validated as a
:class:`~openartifact.runtime.protocol.JobOutcome` (sizes and types), anything else is a failed job. The connection is the job's
lifetime: cancelling :meth:`SandboxRuntime.run` (a stopped run, the engine's deadline) closes it, and the runner removes the
job's container. There is no fallback to running the code here.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from pathlib import Path

from pydantic import ValidationError

from openartifact.runtime.base import Job
from openartifact.runtime.protocol import (
    MAX_OUTCOME_BYTES,
    InputFile,
    JobOutcome,
    JobRequest,
    refusal,
)

logger = logging.getLogger(__name__)

#: Time beyond the job's own timeout for the runner to queue, create, start and remove the container.
GRACE_SECONDS = 60


class SandboxRuntime:
    """Runs every job in a container of its own, through the runner at ``socket``."""

    name = "sandbox"

    def __init__(self, socket: Path) -> None:
        self.socket = socket

    async def run(self, job: Job) -> JobOutcome:
        policy = job.policy
        try:
            request = JobRequest(
                job_id=uuid.uuid4().hex,
                language=policy.language,  # type: ignore[arg-type]  # the policy only lets known languages through
                code=job.code,
                context_json=job.context_json,
                env=dict(job.env),
                limits=policy.limits,
                network=policy.network,
                workspace=policy.workspace,
                kind=policy.job_kind,
                workspace_key=job.workspace_key,
                relay=policy.relay,
                input_files=[InputFile(path=path, content=text) for path, text in job.input_files],
            )
        except ValidationError:
            return refusal(
                "The job cannot be sent to the sandbox (a value is out of range)", "invalid_input"
            )
        try:
            reader, writer = await asyncio.open_unix_connection(
                str(self.socket), limit=MAX_OUTCOME_BYTES
            )
        except OSError as error:
            logger.warning(
                "The sandbox runner at %s cannot be reached (%s)", self.socket, type(error).__name__
            )
            return refusal(
                "The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)",
                "unavailable",
            )
        try:
            writer.write(request.model_dump_json().encode("utf-8") + b"\n")
            await writer.drain()
            try:
                async with asyncio.timeout(policy.limits.timeout_seconds + GRACE_SECONDS):
                    line = await reader.readline()
            except TimeoutError:
                return JobOutcome(timed_out=True, duration=float(policy.limits.timeout_seconds))
            except (ValueError, asyncio.LimitOverrunError):
                return refusal("The sandbox runner's answer is too large", "unknown")
            if not line:
                return refusal(
                    "The sandbox runner ended the connection without an answer", "unavailable"
                )
            try:
                return JobOutcome.model_validate_json(line)
            except ValidationError:
                return refusal(
                    "The sandbox runner answered in a way that cannot be read", "unknown"
                )
        except OSError:
            return refusal("The connection to the sandbox runner broke off", "unavailable")
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
