"""Local isolation and durable files for content runs and releases."""

import json
import os
import re
import tempfile
import uuid
from contextlib import chdir, closing
from pathlib import Path
from typing import Any

from juya.archive import raw_path, read_db, sha256
from juya.backup import restore
from juya.catalog_db import migrate
from juya.evolution import migrate_events
from juya.mvp import migrate_mvp
from juya.parsing import encode, migrate_content
from juya.review import migrate_review

PROJECT = Path(__file__).resolve().parents[2]
TEST_ROOT = PROJECT / "data" / "test-runs"
WORKSPACE_FORMAT = "juya-content-workspace-1"


class IntegrityFailure(ValueError):
    """An immutable input failed a check and requires diagnosis before resuming."""


def read_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return value


def digest_object(value: Any) -> str:
    return sha256(encode(value).encode())


def check_frozen_identity(filename: str, value: dict[str, Any]) -> None:
    frozen = PROJECT / "seeds" / filename
    if frozen.is_file() and read_object(frozen) != value:
        raise IntegrityFailure(f"Frozen edition {filename} has different content; assign a new edition")


def save_json(path: Path, value: Any, *, replace: bool = False) -> None:
    data = (encode(value) + "\n").encode()
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run_key(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Expected a run ID with 32 lowercase hex digits")
    return value


def sandbox(parent: Path = TEST_ROOT, *, snapshot: Path | None = None) -> dict[str, Any]:
    parent = parent.resolve()
    if not parent.is_relative_to(TEST_ROOT.resolve()):
        raise ValueError("Content workspace must be inside data/test-runs")
    parent.mkdir(parents=True, exist_ok=True)
    workspace = parent / uuid.uuid4().hex
    workspace.mkdir()
    root = workspace / "archive"
    if snapshot:
        restore(snapshot.resolve(), root)
        with closing(read_db(root)) as c:
            if c.execute("PRAGMA user_version").fetchone()[0] != 6:
                raise ValueError("Content workspace restore requires a verified v6 snapshot")
    else:
        with chdir(workspace):
            for migration in (migrate, migrate_content, migrate_events, migrate_review, migrate_mvp):
                migration(root)
    (workspace / "runs").mkdir()
    (workspace / "releases").mkdir()
    save_json(workspace / "workspace.json", {"format": WORKSPACE_FORMAT, "id": workspace.name})
    return {"ok": True, "workspace": str(workspace), "data_dir": str(root), "schema_version": 6}


def workspace_for(root: Path) -> Path:
    root = root.resolve()
    workspace = root.parent
    if root.name != "archive" or not workspace.is_relative_to(TEST_ROOT.resolve()):
        raise ValueError("Writes require --data-dir from `juya update-content sandbox --execute`")
    marker = read_object(workspace / "workspace.json")
    if marker != {"format": WORKSPACE_FORMAT, "id": run_key(workspace.name)}:
        raise ValueError("Unrecognized isolated content workspace")
    for path in (
        root / "atlas.sqlite3",
        root / "atlas.sqlite3-wal",
        root / "raw",
        workspace / "runs",
        workspace / "releases",
    ):
        if path.resolve() != path or (path.is_file() and path.stat().st_nlink != 1):
            raise ValueError("Isolated content workspace contains a shared or redirected path")
    with closing(read_db(root)) as c:
        if c.execute("PRAGMA user_version").fetchone()[0] != 6:
            raise ValueError("Content update requires existing schema v6")
    return workspace


def check_raw(root: Path, digest: str, size: int | None = None) -> bytes:
    try:
        data = raw_path(root, digest).read_bytes()
    except (OSError, ValueError) as exc:
        raise IntegrityFailure(f"Cannot read archived artifact {digest}: {exc}") from exc
    if sha256(data) != digest or (size is not None and len(data) != size):
        raise IntegrityFailure(f"Archived artifact size or SHA-256 mismatch: {digest}")
    return data
