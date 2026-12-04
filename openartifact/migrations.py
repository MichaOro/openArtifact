"""The migration chain of distribution 0: ``alembic/`` with its revisions 0001 to the head, the version table ``alembic_version``.

ADR-131, addendum 8. The chain is what ``alembic upgrade head`` always ran: the directory next to the package (``alembic/`` and
``alembic.ini`` sit beside ``openartifact/`` in the source tree and in the image), the models of :data:`openartifact.database.Base`
and the version table under the name Alembic gives it. It is contributed to the slot ``db.migrations`` of the core, whose runner
(:func:`openartifact_core.upgrade_all`) is what the command ``python -m openartifact.migrate`` and the entrypoint of the image call.
"""

from __future__ import annotations

from pathlib import Path

from openartifact_core import MIGRATIONS_SLOT, Chain, DistributionContext

NAME = "openartifact"


def _project_dir() -> Path:
    """Where ``alembic.ini`` and ``alembic/`` sit: the working directory when it has them (the image runs from ``/app``, where
    ``alembic upgrade head`` always found them, while the package lives in ``site-packages``), otherwise beside the package (the
    source tree)."""
    here = Path.cwd()
    if (here / "alembic.ini").is_file() and (here / "alembic" / "env.py").is_file():
        return here
    return Path(__file__).resolve().parent.parent


#: The directory of the migrations and the file that configures the logging of Alembic.
SCRIPT_LOCATION = _project_dir() / "alembic"
CONFIG_FILE = _project_dir() / "alembic.ini"
#: The version table of this chain: the default of Alembic, never renamed (every database made so far has it).
VERSION_TABLE = "alembic_version"


def chain() -> Chain:
    """The chain of distribution 0. The models are imported here, so that every table is on the metadata."""
    from openartifact import models  # noqa: F401  (registers every table on Base.metadata)
    from openartifact.database import Base

    return Chain(
        name=NAME,
        script_location=SCRIPT_LOCATION,
        version_table=VERSION_TABLE,
        metadata=Base.metadata,
    )


def contribute_migrations(ctx: DistributionContext) -> None:
    """Contribute the chain first (order 100): a chain of another distribution fits after it."""
    ctx.contribute(MIGRATIONS_SLOT, NAME, chain(), order=100)
