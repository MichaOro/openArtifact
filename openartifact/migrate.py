"""``python -m openartifact.migrate [upgrade | downgrade <chain> <revision>]``: run the migration chains of the core (ADR-131, addenda 6 and 7).

``upgrade`` (the default) is what ``alembic upgrade head`` did for the one chain, through the runner of the core: with distribution 0
alone it is the same migrations, the same version table and the same log. The image runs it under the lock of the data directory
(``python -m openartifact.process_lock python -m openartifact.migrate``). ``alembic upgrade head`` still works as before.

``downgrade <chain> <revision>`` takes one chain back; it refuses while a chain that needs it still has revisions applied (take that one
back first). There is no command that empties every chain: tests use ``openartifact_core.downgrade_all`` directly.
"""

from __future__ import annotations

import sys

from openartifact.config import Settings
from openartifact.distribution import NAME, build_core
from openartifact.migrations import CONFIG_FILE
from openartifact.start_check import current_revision
from openartifact_core import MigrationError, downgrade_chain, upgrade_all
from openartifact_core.migrate import chains_of, dependents_of

USAGE = "usage: python -m openartifact.migrate [upgrade | downgrade <chain> <revision>]\n"


def _downgrade(name: str, revision: str) -> int:
    registry = build_core(discovery=True)
    chains = {chain.name: chain for _, chain in chains_of(registry, host=NAME)}
    settings = Settings()
    database = settings.data_dir / settings.database_filename
    for dependent in dependents_of(registry, name, host=NAME):
        if current_revision(database, chains[dependent].version_table) is not None:
            sys.stderr.write(
                f"The chain {dependent!r} needs {name!r} and still has revisions applied: downgrade it first "
                f"(python -m openartifact.migrate downgrade {dependent} base).\n"
            )
            return 2
    downgrade_chain(registry, name, revision, config_file=CONFIG_FILE, host=NAME)
    return 0


def _upgrade() -> int:
    """Every chain to its head. A chain that breaks the rules, or a chain of another distribution that fails, stops the run with one
    sentence and the exit code 2 (no refusal: a half migrated schema is worse than no start); the sentence says what was upgraded.
    The host is distribution 0, whatever another distribution claims in its settings."""
    try:
        upgrade_all(build_core(discovery=True), config_file=CONFIG_FILE, host=NAME)
    except MigrationError as error:
        done = (
            f"upgraded before it: {', '.join(error.upgraded)}"
            if error.upgraded
            else "nothing was upgraded"
        )
        sys.stderr.write(f"OpenArtifact cannot migrate: {error}; {done}\n")
        return 2
    return 0


def main(args: list[str]) -> int:
    if args in ([], ["upgrade"]):
        return _upgrade()
    try:
        if len(args) == 3 and args[0] == "downgrade":
            return _downgrade(args[1], args[2])
    except MigrationError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
