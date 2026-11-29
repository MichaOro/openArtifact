"""Commands of the operator besides serving (security remediation WP-08): ``rekey``, ``backup`` and ``restore``.

* ``openartifact rekey`` (SA-07) writes every stored credential again with ``OPENARTIFACT_SECRET_KEY``; values still written with a
  key of ``OPENARTIFACT_SECRET_KEYS_PREVIOUS`` are opened with it. Afterwards the previous keys can be dropped. A value no key
  opens is named and left as it is. It runs while the application is stopped (the data directory's lock).
* ``openartifact backup TARGET`` (SA-15) copies the database with SQLite's backup API, consistent while the application runs,
  and checks the copy (``PRAGMA integrity_check``). ``-`` writes it to stdout (``docker compose exec -T openartifact openartifact
  backup - > backup.db``), so no copy is left on the data volume. Stored credentials stay encrypted in it: keep the secret key
  with the backup, apart from it.
* ``openartifact restore SOURCE`` (SA-15) puts a backup in place of the database while the application is stopped: the file must
  pass the integrity check and be at a revision this code knows (a newer one is refused); the start then migrates it forward.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from openartifact import process_lock
from openartifact.config import DEFAULT_SECRET_KEY, Settings
from openartifact.credentials.crypto import SecretUnreadableError, decrypt_any, encrypt
from openartifact.exceptions import ConfigurationError
from openartifact.start_check import DatabaseState, code_revisions, database_state


class MaintenanceError(Exception):
    """The command cannot do what it was asked; the message says why (exit status 1)."""


@dataclass
class RekeyReport:
    rewritten: int = 0
    current: int = 0
    unreadable: list[str] = field(default_factory=list)


def _database(settings: Settings) -> Path:
    return settings.data_dir / settings.database_filename


def rekey(settings: Settings) -> RekeyReport:
    """Write every stored credential again with the current secret key."""
    if not settings.secret_key or settings.secret_key == DEFAULT_SECRET_KEY:
        raise MaintenanceError("OPENARTIFACT_SECRET_KEY is not set to a key of your own")
    report = RekeyReport()
    with process_lock.hold(settings.data_dir):
        connection = sqlite3.connect(_database(settings))
        try:
            rows = connection.execute("SELECT id, name, value FROM secrets").fetchall()
            for row_id, name, blob in rows:
                try:
                    value, index = decrypt_any(settings.secret_key_ring, name, blob)
                except SecretUnreadableError:
                    report.unreadable.append(name)
                    continue
                if index == 0:
                    report.current += 1
                    continue
                connection.execute(
                    "UPDATE secrets SET value = ? WHERE id = ?",
                    (encrypt(settings.secret_key, name, value), row_id),
                )
                report.rewritten += 1
            connection.commit()
        finally:
            connection.close()
    return report


def _check(path: Path) -> None:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as error:
        raise MaintenanceError(f"{path} is not a SQLite database ({error})") from None
    finally:
        connection.close()
    if not result or result[0] != "ok":
        raise MaintenanceError(f"{path} does not pass the integrity check")


def backup(settings: Settings, target: str) -> Path | None:
    """A consistent, checked copy of the database at ``target`` (``-``: to stdout); the path written, ``None`` for stdout."""
    source = _database(settings)
    if not source.exists():
        raise MaintenanceError(f"There is no database at {source}")
    to_stdout = target == "-"
    path = (
        Path(tempfile.mkstemp(prefix=".backup-", suffix=".db", dir=settings.data_dir)[1])
        if to_stdout
        else Path(target)
    )
    if not to_stdout and path.exists():
        raise MaintenanceError(f"{path} exists: give a new file")
    if not to_stdout:  # readable by its owner only: it holds the data, the encrypted credentials and the token hashes
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        writer = sqlite3.connect(path)
        try:
            reader.backup(writer)
        finally:
            writer.close()
            reader.close()
        _check(path)
        if to_stdout:
            with path.open("rb") as file:
                shutil.copyfileobj(file, sys.stdout.buffer)
            sys.stdout.buffer.flush()
            return None
        return path
    except BaseException:
        if not to_stdout:
            path.unlink(missing_ok=True)
        raise
    finally:
        if to_stdout:
            path.unlink(missing_ok=True)


def restore(settings: Settings, source: Path) -> str | None:
    """Put the backup ``source`` in place of the database (the application must be stopped); the backup's revision."""
    if not source.is_file():
        raise MaintenanceError(f"There is no file at {source}")
    _check(source)
    revisions = code_revisions()
    state, revision = database_state(source, *(revisions or (None, ())))
    # an empty file passes the integrity check too: it holds no OpenArtifact database
    if revision is None:
        raise MaintenanceError(f"{source} holds no OpenArtifact database (no migration revision)")
    if state == DatabaseState.AHEAD:
        raise MaintenanceError(
            f"The backup is at revision {revision}, which this version does not know: use the newer version"
        )
    target = _database(settings)
    with process_lock.hold(settings.data_dir):
        staged = target.with_name(f".{target.name}.restoring")
        shutil.copyfile(source, staged)
        os.chmod(staged, 0o600)
        # the sessions of the backup's time end: a sign-out or a revocation made after the backup must not come back
        connection = sqlite3.connect(staged)
        try:
            with contextlib.suppress(
                sqlite3.OperationalError
            ):  # a backup from before migration 0083 has no sessions
                connection.execute(
                    "UPDATE browser_sessions SET revoked_at = datetime('now') WHERE revoked_at IS NULL"
                )
            tokens = 0
            with contextlib.suppress(sqlite3.OperationalError):
                tokens = connection.execute(
                    "SELECT count(*) FROM internal_credentials WHERE revoked_at IS NULL"
                ).fetchone()[0]
            connection.commit()
        finally:
            connection.close()
        if tokens:
            _say(
                f"{tokens} managed token(s) of the backup are active again: revoke under Credentials what was revoked since"
            )
        for suffix in ("-wal", "-shm"):
            Path(f"{target}{suffix}").unlink(missing_ok=True)
        os.replace(staged, target)
    return revision


def _say(text: str) -> None:
    """A message for the operator: on stderr, because stdout may carry the backup itself."""
    sys.stderr.write(text + "\n")


def main(command: str, arguments: list[str], settings: Settings) -> int:
    """Run one maintenance command; its exit status."""
    try:
        if command == "rekey" and not arguments:
            report = rekey(settings)
            _say(
                f"rewritten with the current key: {report.rewritten}, already current: {report.current}"
                + (
                    f", NOT readable with any key: {', '.join(report.unreadable)}"
                    if report.unreadable
                    else ""
                )
            )
            return 1 if report.unreadable else 0
        if command == "backup" and len(arguments) == 1:
            written = backup(settings, arguments[0])
            if written is not None:
                _say(f"backup written and checked: {written}")
            return 0
        if command == "restore" and len(arguments) == 1:
            revision = restore(settings, Path(arguments[0]))
            _say(f"restored (revision {revision or 'none'}); the next start migrates it forward")
            return 0
    except (MaintenanceError, ConfigurationError) as error:
        sys.stderr.write(f"openartifact {command}: {error}\n")
        return 1
    sys.stderr.write("usage: openartifact [rekey | backup TARGET|- | restore SOURCE]\n")
    return 2
