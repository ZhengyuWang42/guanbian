"""Replay a checked isolated increment through the existing archive pipeline."""

from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
from filelock import FileLock

from juya.archive import now
from juya.backfill import preview
from juya.backup import backup, check_snapshot
from juya.content_update import archive_batch, candidates, inventory, parse_version, read_run
from juya.content_workspace import (
    IntegrityFailure,
    check_raw,
    digest_object,
    read_object,
    save_json,
    workspace_for,
)
from juya.query import connection
from juya.resources import fetch_resource


def unchanged_archive(root: Path, prior: Path) -> dict[str, int]:
    with closing(connection(root)) as db:
        db.execute("ATTACH DATABASE ? AS prior", (prior.as_uri() + "/atlas.sqlite3?mode=ro",))
        changed = {}
        for (name,) in db.execute("SELECT name FROM prior.sqlite_master WHERE type='table'"):
            quoted = '"' + name.replace('"', '""') + '"'
            changed[name] = db.execute(
                f"SELECT count(*) FROM (SELECT * FROM prior.{quoted} EXCEPT SELECT * FROM main.{quoted})"
            ).fetchone()[0]
        if any(changed.values()):
            raise IntegrityFailure(f"Existing archive rows changed during increment: {changed}")
        return changed


def append_verified(
    root: Path, isolated: Path, run_id: str, receipt: Path, checkpoint: Path | None, *, execute: bool
) -> dict[str, Any]:
    root, isolated = root.resolve(), isolated.resolve()
    if root == isolated:
        raise ValueError("Destination and isolated source must be different archives")
    run = read_run(isolated, run_id)
    window = run["window"]
    if run["status"] != "completed" or window["source"] != "official" or window["refresh"]:
        raise ValueError("Append requires a completed official, append-only capture")
    if run["mode"] == "simulation":
        workspace_for(root)
    elif run["mode"] != "online":
        raise ValueError("Unrecognized source capture mode")

    captures = run["steps"]["archive"]["result"]
    resources = {
        key: run["steps"][key]["result"] for key in ("robots", "index", "rss") if key in run["steps"]
    }
    raw = {
        row["url"]: check_raw(isolated, row["sha256"], row["size"])
        for row in [*resources.values(), *captures]
    }
    target_run = {"source_run_id": run_id, "source_run_sha256": digest_object(run), "mode": run["mode"]}
    record = {**target_run, "ok": True, "status": "preview", "captured": [row["date"] for row in captures]}

    def existing() -> set[str]:
        present = set()
        with closing(connection(root)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 6:
                raise ValueError("Append requires the current explicit archive schema")
            for row in captures:
                versions = db.execute(
                    "SELECT v.sha256,a.size FROM versions v JOIN issues i ON i.id=v.issue_id "
                    "JOIN artifacts a ON a.sha256=v.sha256 WHERE i.issue_date=? AND v.source_id='official'",
                    (row["date"],),
                ).fetchall()
                if versions:
                    if not any(version["sha256"] == row["sha256"] for version in versions):
                        raise IntegrityFailure(f"Existing official issue differs: {row['date']}")
                    check_raw(root, row["sha256"], row["size"])
                    present.add(row["date"])
        return present

    if not execute:
        present = existing()
        return {
            **record,
            "already_archived": sorted(present),
            "pending": sorted(set(record["captured"]) - present),
        }

    def guard(url: str) -> None:
        if url not in raw:
            raise ValueError("Unexpected URL during verified byte replay")

    def replay(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        guard(url)
        types = {".md": "text/markdown", ".json": "application/json", ".xml": "application/rss+xml"}
        return httpx.Response(
            200, content=raw[url], headers={"content-type": types.get(Path(url).suffix, "text/plain")}
        )

    with FileLock(str(root / ".maintenance-append.lock"), timeout=30):
        present = existing()
        if receipt.exists():
            state = read_object(receipt)
            if any(state.get(key) != value for key, value in target_run.items()) or state["target"] != str(
                root
            ):
                raise ValueError("Append receipt belongs to another exact capture or target")
            if state["status"] == "completed":
                return state
            if state["status"] == "integrity_failed":
                raise IntegrityFailure(
                    "Diagnose the prior integrity failure before attempting another append"
                )
            checkpoint = Path(state["backup"])
            check_snapshot(checkpoint)
        elif not (set(record["captured"]) - present):
            return {**record, "status": "no_changes", "already_archived": sorted(present), "pending": []}
        else:
            if checkpoint is None:
                raise ValueError("An independent verified-backup destination is required for append")
            checkpoint = checkpoint.resolve()
            before = inventory(root, "official", now())
            backup(root, checkpoint)
            state = {
                **record,
                "status": "applying",
                "backup": str(checkpoint),
                "target": str(root),
                "resources": {},
                "before": before,
                "upstream_requests_during_apply": 0,
            }
            save_json(receipt, state)

        options: dict[str, Any] = {
            "transport": httpx.MockTransport(replay),
            "url_guard": guard,
            "sleep": lambda _: None,
        }
        try:
            for key in resources:
                if key not in state["resources"]:
                    state["resources"][key] = fetch_resource(root, "official", key, **options)
                    save_json(receipt, state, replace=True)
            if "selection" not in state:
                plan = preview(
                    root,
                    "official",
                    window["start"],
                    window["end"],
                    window["limit"],
                    snapshot_id=state["resources"]["index"]["snapshot_id"],
                )
                allowed = {(row["date"], row["url"]) for row in captures if row["date"] not in present}
                if {(row["issue_date"], row["url"]) for row in plan["selected"]} != allowed:
                    raise ValueError("Append plan differs from the verified capture")
                state["selection"] = plan
                save_json(receipt, state, replace=True)
            replayed = archive_batch(root, run, state["selection"], options)
            expected = {row["date"]: row for row in captures}
            parsed = []
            for row in replayed:
                original = expected[row["date"]]
                expected_parse = run["steps"][f"parse/{original['version_id']}"]["result"]
                result = parse_version(root, row, window["parser_version"])
                if row["sha256"] != original["sha256"] or any(
                    result[field] != expected_parse[field] for field in ("status", "news")
                ):
                    raise IntegrityFailure(f"Replay result differs from checked issue: {row['date']}")
                parsed.append(result)
            discovered = candidates(root, tuple(row["id"] for row in parsed))
            after = inventory(root, "official", now())
            before = state["before"]
            if any(after[field] != before[field] for field in ("verified_event_ids", "ledger_revision")):
                raise IntegrityFailure("Existing verified ledger changed during archive replay")
            state.update(
                status="completed",
                ok=True,
                parsed=parsed,
                candidates=discovered,
                after=after,
                unchanged_archive=unchanged_archive(root, checkpoint),
                delta={key: after["counts"][key] - count for key, count in before["counts"].items()},
            )
            state.pop("error", None)
        except IntegrityFailure as exc:
            state.update(status="integrity_failed", ok=False, error=str(exc))
            raise
        except BaseException as exc:
            state.update(
                status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                ok=False,
                error=str(exc),
            )
            raise
        finally:
            save_json(receipt, state, replace=True)
        return state
