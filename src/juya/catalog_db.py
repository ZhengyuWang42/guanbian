"""Explicit, additive v1 -> v2 migration. M0-A's five tables are not rewritten."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from juya.archive import Archive, locked, now, read_db
from juya.backup import backup, default_destination

DDL = [
    """CREATE TABLE catalog_snapshots (
        id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
        kind TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES artifacts(sha256),
        recorded_at TEXT NOT NULL, entry_count INTEGER NOT NULL,
        UNIQUE(source_id,kind,sha256))""",
    """CREATE TABLE catalog_entries (
        id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES catalog_snapshots(id),
        issue_date TEXT NOT NULL, url TEXT NOT NULL, upstream_commit TEXT, expected_blob TEXT,
        UNIQUE(snapshot_id,issue_date))""",
    """CREATE TABLE resource_observations (
        id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
        kind TEXT NOT NULL, url TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
        status TEXT NOT NULL, http_status INTEGER, error TEXT,
        sha256 TEXT REFERENCES artifacts(sha256), snapshot_id INTEGER REFERENCES catalog_snapshots(id),
        etag TEXT, last_modified TEXT, retry_at TEXT)""",
    """CREATE TABLE backfill_batches (
        id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
        snapshot_id INTEGER NOT NULL REFERENCES catalog_snapshots(id),
        start_date TEXT NOT NULL, end_date TEXT NOT NULL, max_items INTEGER NOT NULL,
        refresh INTEGER NOT NULL, created_at TEXT NOT NULL, status TEXT NOT NULL)""",
    """CREATE TABLE backfill_items (
        id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES backfill_batches(id),
        entry_id INTEGER NOT NULL REFERENCES catalog_entries(id), status TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, result_json TEXT, error TEXT, retry_at TEXT,
        UNIQUE(batch_id,entry_id))""",
    "CREATE INDEX catalog_entry_date ON catalog_entries(issue_date)",
    "CREATE INDEX resource_source_kind ON resource_observations(source_id,kind,id)",
]


@contextmanager
def connect(root: Path, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    check = read_db(root)
    version = check.execute("PRAGMA user_version").fetchone()[0]
    check.close()
    if version not in (2, 3, 4, 5, 6):
        raise ValueError("M0-B requires explicit `juya migrate` (backs up v1 first)")
    conn = sqlite3.connect(root / "atlas.sqlite3") if write else read_db(root)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def migrate(root: Path) -> dict[str, Any]:
    with locked(root, create=True):
        archive = Archive(root)
        archive.close()
        conn = read_db(root)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
    if version in (2, 3, 4, 5, 6):
        return {"ok": True, "status": "already_current", "schema_version": version}
    snapshot = default_destination()
    backup(root, snapshot)
    with locked(root):
        conn = sqlite3.connect(root / "atlas.sqlite3")
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Schema changed during migration; retry")
            for statement in DDL:
                conn.execute(statement)
            conn.execute("PRAGMA user_version=2")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    return {"ok": True, "schema_version": 2, "backup": str(snapshot.resolve()), "migrated_at": now()}
