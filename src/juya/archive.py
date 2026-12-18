"""Content-addressed bytes and SQLite provenance, serialized by a process lock."""

import hashlib
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock
from sqlalchemy import URL, create_engine, event, insert, select, update
from sqlalchemy.engine import Engine

from juya.schema import (
    READABLE_VERSIONS,
    SCHEMA_VERSION,
    artifacts,
    fetches,
    issues,
    metadata,
    sources,
    versions,
)
from juya.sources import Target


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def raw_path(root: Path, digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid artifact hash")
    path = root / "raw" / digest[:2] / digest
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Artifact path escapes archive")
    return path


def put_raw(root: Path, data: bytes) -> tuple[str, bool]:
    """Atomic publish using a hard link: never replace an existing hash path."""
    digest = sha256(data)
    path = raw_path(root, digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Existing artifact is corrupt: {digest}; refusing overwrite")
        return digest, False
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"Concurrent artifact corruption: {digest}") from None
            return digest, False
        return digest, True
    finally:
        temporary.unlink(missing_ok=True)


def read_db(root: Path) -> sqlite3.Connection:
    db = root / "atlas.sqlite3"
    if not db.is_file():
        raise ValueError(f"Archive database does not exist: {db}")
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    if conn.execute("PRAGMA user_version").fetchone()[0] not in READABLE_VERSIONS:
        conn.close()
        raise ValueError("Unsupported database schema; explicit migration required")
    return conn


@contextmanager
def locked(root: Path, *, create: bool = False) -> Iterator[None]:
    if create:
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise ValueError(f"Archive directory does not exist: {root}")
    if (root / ".restore-incomplete").exists():
        raise ValueError("Incomplete restore; use a new restore target")
    with FileLock(str(root / ".archive.lock"), timeout=30):
        yield


class Archive:
    """Caller must hold locked(root) for the lifetime of this object."""

    def __init__(self, root: Path):
        self.root = root
        db = root / "atlas.sqlite3"
        existed = db.exists()
        if existed:
            check = read_db(root)
            check.close()
        self.engine: Engine = create_engine(URL.create("sqlite", database=str(db)))

        @event.listens_for(self.engine, "connect")
        def configure(conn: sqlite3.Connection, _: Any) -> None:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")

        if not existed:
            metadata.create_all(self.engine)
            with self.engine.begin() as conn:
                conn.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")
        # A hard kill leaves a durable started record. Never delete that observation.
        with self.engine.begin() as conn:
            conn.execute(
                update(fetches)
                .where(fetches.c.status == "started")
                .values(
                    status="interrupted", finished_at=now(), error="Previous process ended before completion"
                )
            )

    def close(self) -> None:
        self.engine.dispose()

    def start(self, target: Target, run_id: str, attempt: int) -> int:
        with self.engine.begin() as conn:
            if conn.execute(select(sources.c.id).where(sources.c.id == target.source.id)).first() is None:
                conn.execute(insert(sources).values(**asdict(target.source)))
            result = conn.execute(
                insert(fetches)
                .values(
                    run_id=run_id,
                    attempt=attempt,
                    source_id=target.source.id,
                    issue_date=target.issue_date,
                    url=target.url,
                    started_at=now(),
                    status="started",
                )
                .returning(fetches.c.id)
            )
            return int(result.scalar_one())

    def failed(self, observation: int, status: str, error: str, http_status: int | None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(fetches)
                .where(fetches.c.id == observation)
                .values(
                    status=status,
                    error=error,
                    http_status=http_status,
                    finished_at=now(),
                )
            )

    def accept(
        self,
        target: Target,
        observation: int,
        body: bytes,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        digest, new_file = put_raw(self.root, body)
        stamp = now()
        blob = hashlib.sha1(b"blob " + str(len(body)).encode() + b"\0" + body).hexdigest()
        with self.engine.begin() as conn:
            if conn.execute(select(artifacts.c.sha256).where(artifacts.c.sha256 == digest)).first() is None:
                conn.execute(insert(artifacts).values(sha256=digest, size=len(body), created_at=stamp))
            issue: int | None = conn.execute(
                select(issues.c.id).where(
                    issues.c.series == "juya-daily",
                    issues.c.issue_date == target.issue_date,
                )
            ).scalar_one_or_none()
            if issue is None:
                issue = conn.execute(
                    insert(issues)
                    .values(
                        series="juya-daily",
                        issue_date=target.issue_date,
                    )
                    .returning(issues.c.id)
                ).scalar_one()
            version: int | None = conn.execute(
                select(versions.c.id).where(
                    versions.c.source_id == target.source.id,
                    versions.c.issue_id == issue,
                    versions.c.sha256 == digest,
                    versions.c.url == target.url,
                )
            ).scalar_one_or_none()
            unchanged = version is not None
            if version is None:
                version = conn.execute(
                    insert(versions)
                    .values(
                        source_id=target.source.id,
                        issue_id=issue,
                        sha256=digest,
                        url=target.url,
                        upstream_commit=target.upstream_commit,
                        git_blob_sha1=blob if target.upstream_commit else None,
                        quality=target.source.quality,
                        verification=target.source.verification,
                        recorded_at=stamp,
                    )
                    .returning(versions.c.id)
                ).scalar_one()
            conn.execute(
                update(fetches)
                .where(fetches.c.id == observation)
                .values(
                    status="unchanged" if unchanged else "stored",
                    http_status=200,
                    sha256=digest,
                    version_id=version,
                    finished_at=stamp,
                    etag=headers.get("etag"),
                    last_modified=headers.get("last-modified"),
                )
            )
        return {
            "source": target.source.id,
            "date": target.issue_date,
            "url": target.url,
            "status": "unchanged" if unchanged else "stored",
            "sha256": digest,
            "size": len(body),
            "new_file": new_file,
            "version_id": version,
            "fetch_id": observation,
            "upstream_commit": target.upstream_commit,
            "git_blob_sha1": blob if target.upstream_commit else None,
            "quality": target.source.quality,
        }


def verify(root: Path) -> dict[str, Any]:
    """Read-only integrity audit, including DB relations and orphaned files."""
    errors: list[str] = []
    conn = read_db(root)
    try:
        integrity = [row[0] for row in conn.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            errors.extend(integrity)
        if list(conn.execute("PRAGMA foreign_key_check")):
            errors.append("Foreign key violations")
        rows = list(conn.execute("SELECT sha256, size FROM artifacts"))
        known = {row["sha256"] for row in rows}
        for row in rows:
            try:
                body = raw_path(root, row["sha256"]).read_bytes()
                if sha256(body) != row["sha256"] or len(body) != row["size"]:
                    errors.append(f"Artifact hash/size mismatch: {row['sha256']}")
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
        for row in conn.execute("SELECT * FROM versions"):
            try:
                if row["upstream_commit"]:
                    body = raw_path(root, row["sha256"]).read_bytes()
                    blob = hashlib.sha1(b"blob " + str(len(body)).encode() + b"\0" + body).hexdigest()
                    if blob != row["git_blob_sha1"]:
                        errors.append(f"Git blob mismatch: version {row['id']}")
            except OSError:
                pass  # Missing bytes already reported above.
        bad = conn.execute(
            "SELECT f.id FROM fetches f LEFT JOIN versions v ON v.id=f.version_id "
            "LEFT JOIN issues i ON i.id=v.issue_id WHERE f.status IN ('stored','unchanged') "
            "AND (v.id IS NULL OR f.sha256!=v.sha256 OR f.source_id!=v.source_id "
            "OR f.issue_date!=i.issue_date OR f.url!=v.url)"
        ).fetchall()
        if bad:
            errors.append("Successful fetch/version linkage mismatch")
        for path in (root / "raw").glob("*/*"):
            if path.name not in known:
                errors.append(f"Unreferenced or interrupted raw file: {path.relative_to(root)}")
        counts = {
            name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("sources", "issues", "artifacts", "versions", "fetches")
        }
        pending = conn.execute("SELECT COUNT(*) FROM fetches WHERE status='started'").fetchone()[0]
        if pending:
            errors.append(f"Unfinished fetch observations: {pending}")
        if conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
            from juya.catalog_integrity import catalog_errors

            errors.extend(catalog_errors(root, conn))
        if conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
            from juya.parse_integrity import content_errors

            errors.extend(content_errors(root, conn))
        if conn.execute("PRAGMA user_version").fetchone()[0] >= 4:
            from juya.evolution import evolution_errors

            errors.extend(evolution_errors(root, conn))
        if conn.execute("PRAGMA user_version").fetchone()[0] >= 5:
            from juya.review import review_errors

            errors.extend(review_errors(root, conn))
        if conn.execute("PRAGMA user_version").fetchone()[0] >= 6:
            from juya.mvp import mvp_errors

            errors.extend(mvp_errors(root, conn))
        return {"ok": not errors, "errors": errors, "counts": counts, "verified_artifacts": len(rows)}
    finally:
        conn.close()


def coverage(root: Path) -> dict[str, Any]:
    conn = read_db(root)
    try:
        rows = [
            dict(row)
            for row in conn.execute(
                "SELECT i.issue_date, v.source_id, v.quality, v.verification, v.sha256, "
                "a.size, v.url, v.upstream_commit, v.git_blob_sha1, v.recorded_at "
                "FROM versions v JOIN issues i ON i.id=v.issue_id "
                "JOIN artifacts a ON a.sha256=v.sha256 ORDER BY i.issue_date,v.source_id,v.id"
            )
        ]
        return {
            "scope": "Local archived versions; not full historical or fact-verification coverage",
            "archived_dates": sorted({row["issue_date"] for row in rows}),
            "parsed_issues": None,
            "verified_facts": None,
            "versions": rows,
            "fetch_status_counts": {
                row[0]: row[1] for row in conn.execute("SELECT status,COUNT(*) FROM fetches GROUP BY status")
            },
        }
    finally:
        conn.close()


def observations(root: Path) -> list[dict[str, Any]]:
    conn = read_db(root)
    try:
        return [dict(row) for row in conn.execute("SELECT * FROM fetches ORDER BY id")]
    finally:
        conn.close()
