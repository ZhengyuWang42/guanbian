"""Validate v2 provenance against immutable index bytes, not just row counts."""

import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

from juya.archive import raw_path
from juya.discovery import parse_index


def catalog_errors(root: Path, conn: sqlite3.Connection) -> list[str]:
    errors = []
    for snapshot in conn.execute("SELECT * FROM catalog_snapshots"):
        try:
            expected = parse_index(
                snapshot["source_id"],
                raw_path(root, snapshot["sha256"]).read_bytes(),
                rss=snapshot["kind"] == "rss",
            )
            actual = [
                dict(row)
                for row in conn.execute(
                    "SELECT issue_date,url,upstream_commit,expected_blob FROM catalog_entries "
                    "WHERE snapshot_id=? ORDER BY issue_date",
                    (snapshot["id"],),
                )
            ]
            if actual != expected or len(actual) != snapshot["entry_count"]:
                errors.append(f"Catalog snapshot/bytes mismatch: {snapshot['id']}")
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
            errors.append(f"Invalid catalog snapshot {snapshot['id']}: {exc}")
    for row in conn.execute(
        "SELECT r.id FROM resource_observations r LEFT JOIN catalog_snapshots s ON s.id=r.snapshot_id "
        "WHERE r.status='stored' AND (r.sha256 IS NULL OR (r.kind IN ('index','rss') "
        "AND (s.id IS NULL OR s.sha256!=r.sha256 OR s.source_id!=r.source_id OR s.kind!=r.kind)))"
    ):
        errors.append(f"Resource linkage mismatch: {row[0]}")
    if conn.execute("SELECT COUNT(*) FROM resource_observations WHERE status='started'").fetchone()[0]:
        errors.append("Unfinished resource observations")
    for row in conn.execute(
        "SELECT t.id FROM backfill_items t JOIN backfill_batches b ON t.batch_id=b.id "
        "JOIN catalog_entries e ON t.entry_id=e.id WHERE e.snapshot_id!=b.snapshot_id"
    ):
        errors.append(f"Batch snapshot mismatch: {row[0]}")
    return errors
