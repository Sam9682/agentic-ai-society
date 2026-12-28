"""Numbered SQL migrations applied in order and recorded in ``schema_migrations``."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from cli_agentic_society.ids import utc_now_iso

DEFAULT_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")


class MigrationError(Exception):
    """Migration files are inconsistent with each other or with the database."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def discover(directory: Path = DEFAULT_MIGRATIONS_DIR) -> list[Migration]:
    """Read ``NNNN_name.sql`` files. Versions must be unique and contiguous from 1."""
    found: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        m = _NAME_RE.fullmatch(path.name)
        if m is None:
            raise MigrationError(f"bad migration file name: {path.name}")
        found.append(Migration(int(m.group(1)), m.group(2), path.read_text(encoding="utf-8")))
    versions = [m.version for m in found]
    if versions != list(range(1, len(found) + 1)):
        raise MigrationError(f"migration versions must be contiguous from 1, got {versions}")
    return found


def applied_versions(conn: sqlite3.Connection) -> dict[int, str]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if exists is None:
        return {}
    rows = conn.execute("SELECT version, checksum FROM schema_migrations")
    return {int(v): str(c) for v, c in rows}


def migrate(conn: sqlite3.Connection, directory: Path = DEFAULT_MIGRATIONS_DIR) -> list[int]:
    """Apply pending migrations, each in its own transaction. Returns versions applied.

    ``conn`` must be in autocommit mode (``isolation_level=None``). A previously applied
    migration whose file changed is refused.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
        "checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    migrations = discover(directory)
    done = applied_versions(conn)
    known = {m.version for m in migrations}
    unknown = sorted(set(done) - known)
    if unknown:
        raise MigrationError(f"database has migrations not present on disk: {unknown}")
    applied: list[int] = []
    for mig in migrations:
        if mig.version in done:
            if done[mig.version] != mig.checksum:
                raise MigrationError(f"migration {mig.version} changed after being applied")
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            # executescript would auto-COMMIT, so split statements ourselves.
            for stmt in _statements(mig.sql):
                conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, checksum, applied_at) "
                "VALUES (?, ?, ?, ?)",
                (mig.version, mig.name, mig.checksum, utc_now_iso()),
            )
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        applied.append(mig.version)
    return applied


def _statements(sql: str) -> list[str]:
    """Split a script into complete statements using SQLite's own parser."""
    out: list[str] = []
    buf = ""
    for line in sql.splitlines(keepends=True):
        if line.lstrip().startswith("--"):
            continue
        buf += line
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        raise MigrationError("incomplete SQL statement at end of migration")
    return out
