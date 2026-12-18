"""Bounded, persisted batch execution. Preview by default; resume the frozen selection."""

import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from filelock import FileLock

from juya.archive import locked, now
from juya.audit import latest_entries
from juya.catalog_db import connect
from juya.discovery import iso_date
from juya.resources import policy_allows
from juya.sources import SOURCES, Target
from juya.sync import sync


def check_window(start: str, end: str, limit: int) -> None:
    first, last = date.fromisoformat(iso_date(start)), date.fromisoformat(iso_date(end))
    if first > last or (last - first).days > 3660 or not 1 <= limit <= 50:
        raise ValueError("Ordered dates (<=3661 days) and limit 1..50 are required")


def preview(
    root: Path,
    source: str,
    start: str,
    end: str,
    limit: int,
    refresh: bool = False,
    *,
    snapshot_id: int | None = None,
    covered: tuple[str, ...] = (),
) -> dict[str, Any]:
    check_window(start, end, limit)
    snapshot, entries = latest_entries(root, source, snapshot_id)
    if snapshot is None:
        raise ValueError("Run discover successfully before backfill")
    with connect(root) as conn:
        existing = {
            tuple(row)
            for row in conn.execute(
                "SELECT i.issue_date,v.url,v.upstream_commit,v.git_blob_sha1 "
                "FROM versions v JOIN issues i ON v.issue_id=i.id "
                "WHERE v.source_id=?",
                (source,),
            )
        }
    within = [item for item in entries if start <= item["issue_date"] <= end]
    candidates = [
        item
        for item in within
        if refresh
        or (
            item["issue_date"] not in covered
            and (item["issue_date"], item["url"], item["upstream_commit"], item["expected_blob"])
            not in existing
        )
    ]
    return {
        "source": source,
        "snapshot_id": snapshot,
        "start": start,
        "end": end,
        "limit": limit,
        "refresh": refresh,
        "selected": candidates[:limit],
        "already_archived": len(within) - len(candidates),
        "remaining_after_limit": max(0, len(candidates) - limit),
        "execute": False,
    }


def batch_report(root: Path, batch_id: str) -> dict[str, Any]:
    with connect(root) as conn:
        batch = conn.execute("SELECT * FROM backfill_batches WHERE id=?", (batch_id,)).fetchone()
        if batch is None:
            raise ValueError("Unknown backfill batch")
        items = [
            dict(row)
            for row in conn.execute(
                "SELECT t.*,e.issue_date,e.url FROM backfill_items t "
                "JOIN catalog_entries e ON e.id=t.entry_id "
                "WHERE batch_id=? ORDER BY t.id",
                (batch_id,),
            )
        ]
    return {"ok": batch["status"] == "completed", "batch": dict(batch), "items": items}


def fetch_receipt(root: Path, run_id: str) -> dict[str, Any] | None:
    with connect(root) as c:
        row = c.execute(
            "SELECT f.id AS fetch_id,f.source_id AS source,f.issue_date AS date,f.url,f.version_id,"
            "f.status,f.sha256,a.size,v.upstream_commit,v.git_blob_sha1,v.quality "
            "FROM fetches f JOIN versions v ON v.id=f.version_id JOIN artifacts a ON a.sha256=f.sha256 "
            "WHERE f.run_id=? AND f.status IN ('stored','unchanged') ORDER BY f.id DESC LIMIT 1",
            (run_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def execute(
    root: Path,
    plan: dict[str, Any] | None = None,
    *,
    resume: str | None = None,
    batch_id: str | None = None,
    fetch: Callable[..., dict[str, Any]] = sync,
) -> dict[str, Any]:
    with FileLock(str(root / ".backfill.lock"), timeout=30):
        named = batch_id is not None
        if resume and named:
            raise ValueError("Resume and explicit backfill identity are mutually exclusive")
        batch_id = resume or batch_id or uuid.uuid4().hex
        with connect(root) as conn:
            existing = conn.execute("SELECT 1 FROM backfill_batches WHERE id=?", (batch_id,)).fetchone()
        if existing:
            frozen = batch_report(root, batch_id)
            if named and (
                plan is None
                or [
                    frozen["batch"][key]
                    for key in ("source_id", "snapshot_id", "start_date", "end_date", "max_items", "refresh")
                ]
                != [plan[key] for key in ("source", "snapshot_id", "start", "end", "limit", "refresh")]
                or [item["entry_id"] for item in frozen["items"]] != [item["id"] for item in plan["selected"]]
            ):
                raise ValueError("Explicit backfill ID already binds another selection")
            if frozen["ok"]:
                return frozen
        else:
            if resume:
                raise ValueError("Unknown backfill batch")
            if plan is None:
                raise ValueError("Missing batch preview")
            with locked(root), connect(root, write=True) as conn:
                conn.execute(
                    "INSERT INTO backfill_batches VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        batch_id,
                        plan["source"],
                        plan["snapshot_id"],
                        plan["start"],
                        plan["end"],
                        plan["limit"],
                        int(plan["refresh"]),
                        now(),
                        "pending",
                    ),
                )
                for item in plan["selected"]:
                    conn.execute(
                        "INSERT INTO backfill_items(batch_id,entry_id,status) VALUES (?,?,'pending')",
                        (batch_id, item["id"]),
                    )
        with locked(root), connect(root, write=True) as conn:
            batch = conn.execute("SELECT * FROM backfill_batches WHERE id=?", (batch_id,)).fetchone()
            if batch is None:
                raise ValueError("Unknown backfill batch")
            conn.execute("UPDATE backfill_batches SET status='running' WHERE id=?", (batch_id,))
            conn.execute(
                "UPDATE backfill_items SET status='interrupted' WHERE batch_id=? AND status='running'",
                (batch_id,),
            )
            tasks = [
                dict(row)
                for row in conn.execute(
                    "SELECT t.id AS task_id,t.status,t.retry_at,e.* FROM backfill_items t "
                    "JOIN catalog_entries e ON t.entry_id=e.id WHERE t.batch_id=? AND t.status!='completed' "
                    "ORDER BY t.id",
                    (batch_id,),
                )
            ]
        for task in tasks:
            target = Target(
                SOURCES[batch["source_id"]],
                task["issue_date"],
                task["url"],
                task["upstream_commit"],
                task["expected_blob"],
            )
            try:
                run_id = f"{batch_id}-{task['task_id']}"
                result = fetch_receipt(root, run_id) if named else None
                if result is None:
                    if task["retry_at"] and task["retry_at"] > now():
                        raise ValueError(f"Retry deferred until {task['retry_at']}")
                    policy_allows(root, target.source.id, target.url)
                    with locked(root), connect(root, write=True) as conn:
                        conn.execute(
                            "UPDATE backfill_items SET status='running',attempts=attempts+1 WHERE id=?",
                            (task["task_id"],),
                        )
                    options: dict[str, Any] = {"target_override": target}
                    if named:
                        options["run_id"] = run_id
                    result = fetch(root, target.source.id, target.issue_date, **options)
                with locked(root), connect(root, write=True) as conn:
                    conn.execute(
                        "UPDATE backfill_items SET status='completed',result_json=?,error=NULL,retry_at=NULL "
                        "WHERE id=?",
                        (json.dumps(result), task["task_id"]),
                    )
            except BaseException as exc:
                message = f"{type(exc).__name__}: {exc}"
                match = re.search(r"retry deferred for at least ([\d.]+)s", str(exc))
                delay = getattr(exc, "retry_after", None) or (float(match[1]) if match else None)
                retry_at = (
                    (datetime.now(UTC) + timedelta(seconds=delay)).isoformat() if delay else task["retry_at"]
                )
                state = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
                with locked(root), connect(root, write=True) as conn:
                    conn.execute(
                        "UPDATE backfill_items SET status=?,error=?,retry_at=? WHERE id=?",
                        (state, message, retry_at, task["task_id"]),
                    )
                    conn.execute("UPDATE backfill_batches SET status=? WHERE id=?", (state, batch_id))
                if isinstance(exc, KeyboardInterrupt):
                    raise
                if not isinstance(exc, Exception):
                    raise
                return batch_report(root, batch_id)  # Stop on first failure; never hammer remaining dates.
        with locked(root), connect(root, write=True) as conn:
            conn.execute("UPDATE backfill_batches SET status='completed' WHERE id=?", (batch_id,))
        return batch_report(root, batch_id)
