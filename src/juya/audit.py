"""Calendar audit of observations, never an inference that an unlisted issue existed."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from juya.archive import now, raw_path, sha256
from juya.catalog_db import connect
from juya.discovery import iso_date
from juya.sources import SOURCES


def latest_entries(
    root: Path, source: str, snapshot_id: int | None = None
) -> tuple[int | None, list[dict[str, Any]]]:
    with connect(root) as conn:
        if snapshot_id is None:
            row = conn.execute(
                "SELECT snapshot_id FROM resource_observations WHERE source_id=? AND kind='index' "
                "AND status='stored' ORDER BY id DESC LIMIT 1",
                (source,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM catalog_snapshots WHERE id=? AND source_id=? AND kind='index'",
                (snapshot_id, source),
            ).fetchone()
        if row is None:
            return None, []
        return row[0], [
            dict(item)
            for item in conn.execute(
                "SELECT * FROM catalog_entries WHERE snapshot_id=? ORDER BY issue_date",
                (row[0],),
            )
        ]


def audit(
    root: Path, start: str, end: str, *, source: str | None = None, details: bool = False
) -> dict[str, Any]:
    first, last = date.fromisoformat(iso_date(start)), date.fromisoformat(iso_date(end))
    if last < first or (last - first).days > 3660:
        raise ValueError("Audit interval must be ordered and at most 3661 calendar days")
    chosen = [source] if source else list(SOURCES)
    indexed: dict[str, list[str]] = {}
    metadata: dict[str, Any] = {}
    for item in chosen:
        snapshot, entries = latest_entries(root, item)
        for entry in entries:
            indexed.setdefault(entry["issue_date"], []).append(item)
        with connect(root) as conn:
            latest = conn.execute(
                "SELECT * FROM resource_observations WHERE source_id=? "
                "AND kind='index' ORDER BY id DESC LIMIT 1",
                (item,),
            ).fetchone()
        metadata[item] = {
            "snapshot_id": snapshot,
            "indexed_dates": len(entries),
            "latest_attempt": dict(latest) if latest else None,
        }
    with connect(root) as conn:
        versions = [
            dict(row)
            for row in conn.execute(
                "SELECT v.*,i.issue_date,a.size FROM versions v JOIN issues i ON i.id=v.issue_id "
                "JOIN artifacts a ON a.sha256=v.sha256 ORDER BY v.id"
            )
            if row["source_id"] in chosen
        ]
        attempts = [
            dict(row)
            for row in conn.execute("SELECT * FROM fetches ORDER BY id")
            if row["source_id"] in chosen
        ]
    available: dict[str, set[str]] = {}
    corrupt: set[str] = set()
    quality: Counter[str] = Counter()
    for row in versions:
        if not start <= row["issue_date"] <= end:
            continue
        try:
            body = raw_path(root, row["sha256"]).read_bytes()
            good = sha256(body) == row["sha256"] and len(body) == row["size"]
        except OSError:
            good = False
        if good:
            available.setdefault(row["issue_date"], set()).add(row["source_id"])
            quality[row["quality"]] += 1
        else:
            corrupt.add(row["issue_date"])
    latest_fetch = {(item["source_id"], item["issue_date"]): item for item in attempts}
    rows: list[dict[str, Any]] = []
    for offset in range((last - first).days + 1):
        day = (first + timedelta(days=offset)).isoformat()
        failed = [
            s for s in chosen if latest_fetch.get((s, day), {}).get("status") in {"failed", "interrupted"}
        ]
        if day in available:
            state = "archived"
        elif day in corrupt:
            state = "archive_corrupt"
        elif failed:
            state = "download_failed"
        elif day in indexed:
            state = "discovered_not_downloaded"
        elif indexed and min(indexed) <= day <= max(indexed):
            state = "not_listed_in_current_sources"
        else:
            state = "coverage_unknown"
        rows.append(
            {
                "date": day,
                "state": state,
                "listed_by": indexed.get(day, []),
                "archived_by": sorted(available.get(day, set())),
                "failed_sources": failed,
                "has_corrupt_version": day in corrupt,
            }
        )
    intervals: list[dict[str, Any]] = []
    for row in rows:
        if intervals and intervals[-1]["state"] == row["state"]:
            intervals[-1]["end"] = row["date"]
            intervals[-1]["days"] += 1
        else:
            intervals.append({"state": row["state"], "start": row["date"], "end": row["date"], "days": 1})
    discovered = sum(bool(row["listed_by"]) for row in rows)
    result: dict[str, Any] = {
        "scope": "Index observations and local integrity; NOT publication obligations or verified facts",
        "start": start,
        "end": end,
        "audited_at": now(),
        "calendar_days": len(rows),
        "discovered_dates": discovered,
        "directory_coverage_ratio": discovered / len(rows),
        "overlapping_dates": sum(len(row["listed_by"]) > 1 for row in rows),
        "state_counts": dict(Counter(row["state"] for row in rows)),
        "intervals": intervals,
        "quality_version_counts": dict(quality),
        "sources": metadata,
        "parsed_issues": None,
        "verified_facts": None,
    }
    if details:
        result["dates"] = rows
    return result
