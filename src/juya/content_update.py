"""Orchestrate existing acquisition, parsing and candidate mechanisms by a durable run ID."""

import json
import sqlite3
import uuid
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
from filelock import FileLock

from juya.archive import now, sha256
from juya.audit import latest_entries
from juya.backfill import batch_report, check_window, execute, preview
from juya.content_workspace import (
    IntegrityFailure,
    check_raw,
    digest_object,
    read_object,
    run_key,
    save_json,
    workspace_for,
)
from juya.discovery import POLICY_URLS
from juya.markdown_parser import PARSER_VERSION, PARSERS
from juya.parse_integrity import content_errors
from juya.parsing import parse_archive
from juya.query import Context, connection, dataset_revision, project
from juya.resources import fetch_resource, source_cooldown
from juya.review import RULE_VERSION, discover_candidates
from juya.sources import SOURCES
from juya.sync import check_url, sync
from juya.temporal import SHANGHAI

RUN_FORMAT = "juya-content-run-1"
FIXTURE_FORMAT = "juya-content-fixture-1"


class ContentInterrupted(KeyboardInterrupt):
    def __init__(self, run_id: str):
        self.run_id = run_id


@dataclass(frozen=True)
class Window:
    source: str
    start: str
    end: str
    limit: int
    refresh: bool = False
    rss: bool = False
    parser_version: str = PARSER_VERSION

    def __post_init__(self) -> None:
        check_window(self.start, self.end, self.limit)
        if self.source not in SOURCES or (self.rss and self.source != "official"):
            raise ValueError("Use a registered source; RSS belongs to the official source")
        if self.parser_version not in PARSERS:
            raise ValueError("Unknown registered parser version")


def source_observations(c: sqlite3.Connection, source: str) -> dict[str, Any]:
    def latest(success: bool) -> dict[str, Any] | None:
        row = c.execute(
            "SELECT id,kind,status,http_status,finished_at,sha256,snapshot_id,error,retry_at "
            "FROM resource_observations WHERE source_id=? AND kind='index' "
            + ("AND status='stored' " if success else "")
            + "ORDER BY id DESC LIMIT 1",
            (source,),
        ).fetchone()
        return dict(row) if row is not None else None

    return {"last_success": latest(True), "latest_attempt": latest(False)}


def plan_run(root: Path, window: Window) -> dict[str, Any]:
    with closing(connection(root)) as c:
        observations = source_observations(c, window.source)
    last = observations["last_success"]
    plan = (
        preview(
            root,
            window.source,
            window.start,
            window.end,
            window.limit,
            window.refresh,
            snapshot_id=last["snapshot_id"],
        )
        if last
        else None
    )
    return {
        "ok": True,
        "execute": False,
        "window": asdict(window),
        "observations": observations,
        "selection": plan,
        "retry_at": source_cooldown(root, window.source),
        "selection_basis": "stored_complete_index" if plan else "no_stored_complete_index",
    }


def inventory(root: Path, source: str, timestamp: str) -> dict[str, Any]:
    with closing(connection(root)) as c:
        if [r[0] for r in c.execute("PRAGMA integrity_check")] != ["ok"] or c.execute(
            "PRAGMA foreign_key_check"
        ).fetchone():
            raise IntegrityFailure("Archive database integrity or foreign keys failed")
        ctx = Context(
            datetime.fromisoformat(timestamp).astimezone(SHANGHAI).date().isoformat(),
            "retrospective",
            observed_now=timestamp,
        )
        events = project(root, c, ctx)
        verified = sorted(e["id"] for e in events if "verified" in e["statuses"])
        tables = (
            "issues",
            "artifacts",
            "versions",
            "news_items",
            "news_revisions",
            "parsed_issues",
            "event_candidates",
            "event_revisions",
            "assertion_revisions",
        )
        counts = {table: c.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}
        return {
            "counts": counts,
            "verified_event_ids": verified,
            "retracted_event_ids": sorted(e["id"] for e in events if "retracted" in e["statuses"]),
            "ledger_revision": dataset_revision(c),
            "source": source_observations(c, source),
        }


class Run:
    def __init__(self, workspace: Path, report: dict[str, Any]):
        self.report = report
        self.path = workspace / "runs" / run_key(report["id"]) / "report.json"

    def save(self) -> None:
        if "daily" in self.report:
            self.report["steps_sha256"] = digest_object(self.report["steps"])
        save_json(self.path, self.report, replace=True)

    def step(self, name: str, action: Callable[[], Any]) -> Any:
        stages = self.report["steps"]
        step = stages.setdefault(name, {"attempts": []})
        if step.get("status") == "completed":
            return step["result"]
        if step.get("status") == "running":
            step["attempts"][-1].update(status="interrupted", reason="Process ended before checkpoint")
        attempt: dict[str, Any] = {"started_at": now(), "status": "running"}
        step["attempts"].append(attempt)
        step["status"] = "running"
        self.report["checkpoint"] = name
        self.save()
        try:
            result = action()
        except BaseException as exc:
            attempt.update(
                status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                reason=f"{type(exc).__name__}: {exc}",
            )
            raise
        else:
            attempt["status"] = "completed"
            step["result"] = result
            return result
        finally:
            end = now()
            attempt.update(finished_at=end, elapsed_seconds=elapsed(attempt["started_at"], end))
            step["status"] = attempt["status"]
            self.save()


def elapsed(start: str, end: str) -> float:
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 6)


def read_run(root: Path, run_id: str) -> dict[str, Any]:
    report = read_object(workspace_for(root) / "runs" / run_key(run_id) / "report.json")
    if report.get("format") != RUN_FORMAT or report.get("id") != run_id:
        raise ValueError("Run report does not match its ID")
    return report


def load_fixture(path: Path) -> tuple[str, dict[str, Any]]:
    body = path.read_bytes()
    fixture = json.loads(body.decode("utf-8-sig"))
    if (
        not isinstance(fixture, dict)
        or fixture.get("format") != FIXTURE_FORMAT
        or not isinstance(fixture.get("responses"), dict)
    ):
        raise ValueError("Expected a juya-content-fixture-1 response map")
    return sha256(body), fixture["responses"]


def fixture_options(run: Run, responses: dict[str, Any] | None) -> dict[str, Any]:
    if responses is None:
        return {}

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        options = responses.get(url)
        if not isinstance(options, list) or not options:
            raise ValueError(f"No offline fixture response for {request.method} {url}")
        counter = run.report["fixture_requests"]
        index = counter.get(url, 0)
        counter[url] = index + 1
        run.save()
        spec = options[min(index, len(options) - 1)]
        if spec.get("interrupt"):
            raise KeyboardInterrupt("Fixture interrupted the request")
        return httpx.Response(
            spec.get("status", 200),
            headers=spec.get("headers", {}),
            content=spec.get("text", "").encode(),
            request=request,
        )

    return {"transport": httpx.MockTransport(respond), "url_guard": lambda _: None, "sleep": lambda _: None}


def resource(root: Path, run: Run, source: str, kind: str, options: dict[str, Any]) -> dict[str, Any]:
    step = run.report["steps"][kind]
    ids: list[int] = step.setdefault("observation_ids", [])
    with closing(connection(root)) as c:
        matches = [
            c.execute(
                "SELECT o.*,s.entry_count FROM resource_observations o LEFT JOIN catalog_snapshots s "
                "ON s.id=o.snapshot_id WHERE o.id=? AND o.source_id=? AND o.kind=?",
                (i, source, kind),
            ).fetchone()
            for i in reversed(ids)
        ]
    row = next((r for r in matches if r and r["status"] == "stored"), None)
    if row is not None:
        check_raw(root, row["sha256"])
        return {
            "observation_id": row["id"],
            "sha256": row["sha256"],
            "snapshot_id": row["snapshot_id"],
            "entries": row["entry_count"] or 0,
            "observed_at": row["finished_at"],
        }

    def started(identifier: int) -> None:
        ids.append(identifier)
        run.save()

    result = fetch_resource(root, source, kind, on_started=started, **options)
    check_raw(root, result["sha256"], result["size"])
    return result


def freeze_selection(
    root: Path, window: Window, snapshot_id: int, previous: int | None, covered: tuple[str, ...] = ()
) -> dict[str, Any]:
    def entries(sid: int) -> dict[str, tuple[str, str | None, str | None]]:
        return {
            e["issue_date"]: (e["url"], e["upstream_commit"], e["expected_blob"])
            for e in latest_entries(root, window.source, sid)[1]
            if window.start <= e["issue_date"] <= window.end
        }

    prior = entries(previous) if previous is not None else {}
    current = entries(snapshot_id)
    plan = preview(
        root,
        window.source,
        window.start,
        window.end,
        window.limit,
        window.refresh,
        snapshot_id=snapshot_id,
        covered=covered,
    )
    plan["catalog_delta"] = {
        "in_window": len(current),
        "added": sorted(current.keys() - prior.keys()),
        "changed": sorted(k for k in current.keys() & prior.keys() if current[k] != prior[k]),
        "no_longer_listed": sorted(prior.keys() - current.keys()),
    }
    return plan


def archive_batch(
    root: Path, report: dict[str, Any], plan: dict[str, Any], options: dict[str, Any]
) -> list[Any]:
    # Verify receipts that survived a crash before continuing to later tasks in the same batch.
    with closing(connection(root)) as c:
        for row in c.execute(
            "SELECT DISTINCT a.sha256,a.size FROM fetches f JOIN artifacts a ON a.sha256=f.sha256 "
            "WHERE f.run_id LIKE ? AND f.status IN ('stored','unchanged')",
            (report["id"] + "-%",),
        ):
            check_raw(root, row["sha256"], row["size"])

    def fetch(data_root: Path, source: str, day: str, **kwargs: Any) -> dict[str, Any]:
        receipt = sync(data_root, source, day, **(options | kwargs))
        check_raw(data_root, receipt["sha256"], receipt["size"])
        return receipt

    result = execute(root, plan, batch_id=report["id"], fetch=fetch)
    if not result["ok"]:
        task = next(item for item in result["items"] if item["status"] == "failed")
        if task["error"].startswith("IntegrityFailure:"):
            raise IntegrityFailure(task["error"])
        raise ValueError(task["error"])
    return [json.loads(item["result_json"]) for item in result["items"]]


def parse_version(root: Path, receipt: dict[str, Any], parser: str) -> dict[str, Any]:
    version = receipt["version_id"]
    with closing(connection(root)) as c:
        row = c.execute(
            "SELECT id,status,result_hash,parsed_at FROM parsed_issues "
            "WHERE version_id=? AND parser_version=?",
            (version, parser),
        ).fetchone()
    if row is None:
        result = parse_archive(root, version_ids=(version,), parser_version=parser, execute=True)["results"][
            0
        ]
        if "error" in result:
            raise IntegrityFailure(result["error"])
        with closing(connection(root)) as c:
            row = c.execute(
                "SELECT id,status,result_hash,parsed_at FROM parsed_issues "
                "WHERE version_id=? AND parser_version=?",
                (version, parser),
            ).fetchone()
    if row is None:
        raise IntegrityFailure("Missing recorded parse result")
    with closing(connection(root)) as c:
        if errors := content_errors(root, c, parse_ids=(row["id"],)):
            raise IntegrityFailure("; ".join(errors))
        news = c.execute("SELECT count(*) FROM news_revisions WHERE result_id=?", (row["id"],)).fetchone()[0]
    return {"version_id": version, **dict(row), "news": news}


def candidates(root: Path, parse_ids: tuple[str, ...]) -> list[dict[str, Any]]:
    if not parse_ids:
        return []
    result = discover_candidates(root, parse_ids=parse_ids, execute=True, limit=None)
    keys = ("id", "news_id", "parse_id", "proposed_change", "organization_key", "quality", "version_id")
    return [{key: row[key] for key in keys} for row in result["candidates"]]


def complete_report(root: Path, report: dict[str, Any], window: Window) -> None:
    finished = now()
    report.update(finished_at=finished, elapsed_seconds=elapsed(report["started_at"], finished))
    try:
        after = inventory(root, window.source, finished)
    except (OSError, sqlite3.Error, ValueError) as exc:
        report.update(ok=False, status="integrity_failed", integrity_error=str(exc))
        return
    before = report["before"]
    report["after"] = after
    old, new = set(before["verified_event_ids"]), set(after["verified_event_ids"])
    report["verified"] = {
        "before": len(old),
        "after": len(new),
        "new": sorted(new - old),
        "removed_from_current": sorted(old - new),
        "retracted": sorted((old - new) & set(after["retracted_event_ids"])),
        "audit_changes_automatically_written": 0,
    }
    report["delta"] = {k: v - before["counts"][k] for k, v in after["counts"].items()}
    try:
        batch = batch_report(root, report["id"])
    except ValueError:
        batch = None
    report["backfill"] = batch
    steps: dict[str, Any] = report["steps"]
    parsed = [
        data["result"]
        for name, data in steps.items()
        if name.startswith("parse/") and data["status"] == "completed"
    ]
    report["parsed"] = {"counts": dict(Counter(item["status"] for item in parsed)), "versions": parsed}
    refs = steps.get("candidates", {}).get("result", [])
    with closing(connection(root)) as c:
        counts: Counter[str] = Counter()
        for ref in refs:
            latest = c.execute(
                "SELECT id,decision FROM review_decisions WHERE candidate_id=? "
                "ORDER BY sequence DESC LIMIT 1",
                (ref["id"],),
            ).fetchone()
            counts[latest["decision"] if latest else "pending"] += 1
        report["candidate_result"] = {"rows": refs, "status_counts": dict(counts), "rule": RULE_VERSION}
        report["requests"] = {
            "resources": [
                dict(row)
                for step in steps.values()
                for identifier in step.get("observation_ids", [])
                for row in c.execute(
                    "SELECT id,kind,status,http_status,finished_at,error,sha256,"
                    "snapshot_id,retry_at FROM resource_observations WHERE id=?",
                    (identifier,),
                )
            ],
            "reports": [
                dict(row)
                for row in c.execute(
                    "SELECT id,issue_date,status,http_status,sha256,version_id,attempt,finished_at,error "
                    "FROM fetches "
                    "WHERE run_id LIKE ? ORDER BY id",
                    (report["id"] + "-%",),
                )
            ],
        }
        receipts = {row["sha256"] for row in report["requests"]["reports"] if row["sha256"]}
        new_raw = sum(
            c.execute("SELECT created_at FROM artifacts WHERE sha256=?", (key,)).fetchone()[0]
            >= report["started_at"]
            for key in receipts
        )
        report["archived_content"] = {
            "distinct_sha256": len(receipts),
            "new_raw": new_raw,
            "reused_raw": len(receipts) - new_raw,
        }
    report["retry_at"] = source_cooldown(root, window.source)


def run_content(
    root: Path,
    window: Window | None = None,
    *,
    fixture: Path | None = None,
    online: bool = False,
    resume: str | None = None,
    daily: dict[str, Any] | None = None,
) -> dict[str, Any]:
    workspace = workspace_for(root)
    if (fixture is None) == (not online):
        raise ValueError(
            "Choose a fixed --fixture or explicitly authorize --online in the isolated workspace"
        )
    fixture_hash, responses = load_fixture(fixture) if fixture else (None, None)
    mode = "online" if online else "simulation"
    with FileLock(str(workspace / ".content.lock"), timeout=30):
        marker = workspace / "mode.json"
        if marker.is_file() and read_object(marker).get("mode") != mode:
            raise ValueError("Live and simulated observations require separate isolated workspaces")
        if daily:
            if online != daily["online"] or fixture_hash != daily["fixture_sha256"]:
                raise ValueError("Daily input mode mismatch")
            intent = {k: v for k, v in daily.items() if k not in ("approved", "id")}
            if (
                digest_object(intent) != daily["approved"]
                or daily["approved"][:32] != daily["id"]
                or daily["target"] != str(root.resolve())
                or not window
                or asdict(window) != daily["window"]
            ):
                raise ValueError("Unapproved daily scope")
            key = run_key(daily["id"])
            if (workspace / "runs" / key / "report.json").exists():
                resume = key
                window = None
        if resume:
            report = read_run(root, resume)
            if report.get("daily") != daily or (daily and report["window"] != daily["window"]):
                raise ValueError("Resume via daily with original approved inputs")
            if window is not None or (mode, fixture_hash) != (report["mode"], report["fixture_sha256"]):
                raise ValueError("Resume requires the original source window and fixture bytes")
            if daily and digest_object(report["steps"]) != report.get("steps_sha256"):
                raise IntegrityFailure("Daily checkpoint mismatch")
            if daily and report["status"] == "integrity_failed":
                raise IntegrityFailure("Inspect integrity failure before further simulation")
            if report["status"] in {"completed", "needs_attention"}:
                return report
            window = Window(**report["window"])
            if daily and (until := source_cooldown(root, window.source)):
                raise ValueError(f"Source retry deferred until {until}")
        else:
            if window is None:
                raise ValueError("A source window is required")
            if until := source_cooldown(root, window.source):
                raise ValueError(f"Source retry deferred until {until}")
            started = now()
            report = {
                "format": RUN_FORMAT,
                "id": daily["id"] if daily else uuid.uuid4().hex,
                **({"daily": daily} if daily else {}),
                "mode": mode,
                "status": "running",
                "started_at": started,
                "timezone": "Asia/Shanghai",
                "window": asdict(window),
                "fixture_sha256": fixture_hash,
                "fixture_requests": {},
                "steps": {},
                "registry": asdict(SOURCES[window.source]),
                "publication": None,
                "before": inventory(root, window.source, started),
            }
            (workspace / "runs" / report["id"]).mkdir()
        if not marker.exists():
            save_json(marker, {"mode": mode})
        run = Run(workspace, report)
        report.pop("error", None)
        report.pop("integrity_error", None)
        report.update(status="running", ok=False)
        run.save()
        options = fixture_options(run, responses)
        if daily and online:

            def guard(url: str) -> None:
                attempts = report.setdefault("daily_requests", [])
                if len(attempts) >= report["daily"]["request_budget"]:
                    raise ValueError("Daily request budget exhausted")
                attempts.append({"url": url, "at": now()})
                run.save()
                check_url(url)

            options["url_guard"] = guard
        try:
            for kind in (*POLICY_URLS[window.source], "index", *(["rss"] if window.rss else [])):
                selected = run.step(kind, partial(resource, root, run, window.source, kind, options))
                check_raw(root, selected["sha256"])
            source = report["before"]["source"]["last_success"]
            plan = run.step(
                "selection",
                lambda: freeze_selection(
                    root,
                    window,
                    report["steps"]["index"]["result"]["snapshot_id"],
                    source["snapshot_id"] if source else None,
                    tuple(daily["archived"]) if daily else (),
                ),
            )
            artifacts = run.step("archive", lambda: archive_batch(root, report, plan, options))
            for receipt in artifacts:
                check_raw(root, receipt["sha256"], receipt["size"])
            parsed = [
                run.step(
                    f"parse/{receipt['version_id']}",
                    partial(parse_version, root, receipt, window.parser_version),
                )
                for receipt in artifacts
            ]
            parse_ids = tuple(result["id"] for result in parsed if result["status"] in {"success", "partial"})
            run.step("candidates", lambda: candidates(root, parse_ids))
            failed = any(result["status"] == "failed" for result in parsed)
            report.update(status="needs_attention" if failed else "completed", ok=not failed)
        except KeyboardInterrupt as exc:
            report.update(status="interrupted", error="Interrupted; resume the existing run ID")
            raise ContentInterrupted(report["id"]) from exc
        except (OSError, sqlite3.Error, ValueError) as exc:
            report.update(
                status="integrity_failed" if isinstance(exc, IntegrityFailure) else "failed", error=str(exc)
            )
        finally:
            complete_report(root, report, window)
            run.save()
        return report
