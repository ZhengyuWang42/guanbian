"""Verified directory snapshots; restore always requires a nonexistent target."""

import json
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from juya.archive import locked, now, raw_path, read_db, sha256, verify
from juya.schema import READABLE_VERSIONS


def expected_files(root: Path) -> list[str]:
    conn = read_db(root)
    try:
        return ["atlas.sqlite3"] + [
            raw_path(root, row[0]).relative_to(root).as_posix()
            for row in conn.execute("SELECT sha256 FROM artifacts ORDER BY sha256")
        ]
    finally:
        conn.close()


def check_snapshot(snapshot: Path) -> dict[str, Any]:
    if (snapshot / ".backup-incomplete").exists():
        raise ValueError("Backup is incomplete")
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") not in READABLE_VERSIONS or manifest.get("format") != "juya-backup-v1":
        raise ValueError("Unsupported backup format")
    check = read_db(snapshot)
    try:
        if check.execute("PRAGMA user_version").fetchone()[0] != manifest["schema_version"]:
            raise ValueError("Backup schema version mismatch")
    finally:
        check.close()
    files = manifest["files"]
    if not isinstance(files, dict) or set(files) != set(expected_files(snapshot)):
        raise ValueError("Backup manifest does not match database artifacts")
    for name, digest in files.items():
        path = snapshot / name
        if not path.resolve().is_relative_to(snapshot.resolve()) or path.is_symlink():
            raise ValueError("Unsafe backup path")
        if sha256(path.read_bytes()) != digest:
            raise ValueError(f"Backup checksum mismatch: {name}")
    result = verify(snapshot)
    if not result["ok"]:
        raise ValueError(f"Backup integrity failed: {result['errors']}")
    return result


def backup(root: Path, destination: Path) -> dict[str, Any]:
    root, destination = root.resolve(), destination.resolve()
    if destination == root or destination.is_relative_to(root):
        raise ValueError("Backup must be outside the source archive directory")
    with locked(root):
        audit = verify(root)
        if not audit["ok"]:
            raise ValueError(f"Refusing backup of damaged archive: {audit['errors']}")
        destination.mkdir(parents=True, exist_ok=False)
        marker = destination / ".backup-incomplete"
        marker.write_text("Do not restore until finalized", encoding="utf-8")
        source_conn = read_db(root)
        target_conn = sqlite3.connect(destination / "atlas.sqlite3")
        try:
            source_conn.backup(target_conn)
        finally:
            target_conn.close()
            source_conn.close()
        for name in expected_files(destination):
            if name == "atlas.sqlite3":
                continue
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, target)
        schema_check = read_db(destination)
        try:
            schema_version = schema_check.execute("PRAGMA user_version").fetchone()[0]
        finally:
            schema_check.close()
        manifest = {
            "format": "juya-backup-v1",
            "schema_version": schema_version,
            "created_at": now(),
            "application_version": "0.1.0",
            "files": {
                name: sha256((destination / name).read_bytes()) for name in expected_files(destination)
            },
        }
        (destination / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        result = verify(destination)
        if not result["ok"]:
            raise ValueError(f"Snapshot verification failed: {result['errors']}")
        marker.unlink()
        check_snapshot(destination)
        return {"backup": str(destination), **result}


def restore(snapshot: Path, target: Path) -> dict[str, Any]:
    snapshot, target = snapshot.resolve(), target.resolve()
    if target.exists():
        raise ValueError("Restore target already exists; never overwrite an existing archive")
    if target.is_relative_to(snapshot) or snapshot.is_relative_to(target):
        raise ValueError("Restore target and backup must be separate directories")
    check_snapshot(snapshot)
    target.mkdir(parents=True, exist_ok=False)
    marker = target / ".restore-incomplete"
    marker.write_text("Do not use until verification completes", encoding="utf-8")
    for name in expected_files(snapshot):
        output = target / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(snapshot / name, output)
    # Re-check manifest hashes after copying, so a changed backup fails closed.
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    for name in expected_files(target):
        if sha256((target / name).read_bytes()) != manifest["files"][name]:
            raise ValueError(f"Restored checksum mismatch: {name}")
    audit = verify(target)
    if not audit["ok"]:
        raise ValueError(f"Restored archive failed verification: {audit['errors']}")
    marker.unlink()
    return {"restored_to": str(target), **audit}


def default_destination() -> Path:
    return Path("backups") / (now().replace(":", "-") + "-" + uuid.uuid4().hex[:8])
