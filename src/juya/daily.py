"""Read a quiescent v6 baseline, then optionally simulate in a content workspace."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from juya.archive import now, sha256
from juya.content_update import Window, load_fixture, run_content, source_observations
from juya.content_workspace import (
    PROJECT,
    IntegrityFailure,
    check_raw,
    digest_object,
    read_object,
    workspace_for,
)
from juya.paths import require_archive
from juya.query import Context, dataset_revision, project
from juya.review import ORGANIZATIONS
from juya.sources import SOURCES
from juya.temporal import SHANGHAI


def _check_daily_nodes(seeds: Path, official: dict[str, Any], folder: Path, edition: str) -> None:
    """Check each retained batch against its original node edition."""
    from juya.knowledge_maintenance import checked_source

    batches = {"v210-7": {f"daily1215-{n}" for n in (1, 4, 5, 7, 10, 12, 14, 17, 20)}}
    if edition in ("v210-8", "v210-9"):
        batches["v210-8"] = {f"daily1216-{n}" for n in (4, 5, 6, 7, 9, 10, 11, 15)}
    if edition == "v210-9":
        batches[edition] = {f"daily1217-{n}" for n in (1, 2, 5, 7, 9, 10, 12, 13, 16, 18)}
    if set(official) != {"card", "metadata"}.union(*batches.values()):
        raise IntegrityFailure("Incomplete daily receipts")
    models = read_object(seeds / f"history-preview-{edition}.json")["models"]["items"]
    products = read_object(seeds / f"product-history-{edition}.json")["items"]
    for version, keys in batches.items():
        verified = {k: checked_source(official[k], folder, version) for k in keys}
        seen = set()
        for node in [*models, *products]:
            if node.get("reference_edition") not in {
                f"history-preview-{version}",
                f"product-history-{version}",
            }:
                continue
            if not node.get("sources"):
                raise IntegrityFailure("Missing daily node source")
            for source in node["sources"]:
                key = source.get("key")
                if source != verified.get(key):
                    raise IntegrityFailure("Daily node source mismatch")
                seen.add(key)
        if seen != keys:
            raise IntegrityFailure("Unlinked daily observations")


def frozen_inputs(root: Path) -> dict[str, Any]:
    # Only an explicit selection activates a delivered pair. Never scan for the newest.
    pointer = root / "active-curation.json"
    selected = None
    try:
        raw = pointer.read_bytes()
    except FileNotFoundError:
        if pointer.is_symlink():
            raise IntegrityFailure("Broken selection link") from None
        edition = "v210-4"
        seeds = PROJECT / "seeds"
    else:
        selected = json.loads(raw)
        if not isinstance(selected, dict) or selected.get("edition") not in (
            "v210-5",
            "v210-6",
            "v210-7",
            "v210-8",
            "v210-9",
        ):
            raise IntegrityFailure("Unknown active edition")
        edition = selected["edition"]
        seeds = root / "delivery" / edition
    manifest = seeds / f"atlas-curation-{edition}.json"
    group = read_object(manifest)
    keys = {"history_preview", "knowledge", "product_history", "presentation"}
    if group["edition"] != edition or set(group["assets"]) != keys:
        raise IntegrityFailure("Unexpected frozen group")
    files = [manifest]
    for key, entry in group["assets"].items():
        asset = seeds / f"{key.replace('_', '-')}-{edition}.json"
        if entry["edition"] != asset.stem or digest_object(read_object(asset)) != entry["sha256"]:
            raise IntegrityFailure(f"Frozen asset mismatch: {key}")
        files.append(asset)
    hashes = {p.name: sha256(p.read_bytes()) for p in files}
    external = root / "frozen-manifests"
    if external.is_dir() and any(sha256((external / k).read_bytes()) != v for k, v in hashes.items()):
        raise IntegrityFailure("External frozen group mismatch")
    receipts = seeds / "maintenance" / edition / "source-receipts.json"
    if selected is None:
        official = read_object(receipts)["official"]
    else:
        receipts = root / "curation-evidence" / edition / "receipts.json"
        if not external.is_dir() or selected != {
            "edition": edition,
            "seeds": hashes,
            "receipts_sha256": sha256(receipts.read_bytes()),
        }:
            raise IntegrityFailure("Active pair does not match its registration")
        official = read_object(receipts)
        if edition in ("v210-6", "v210-7", "v210-8", "v210-9"):
            from juya.knowledge_maintenance import checked_source

            knowledge = read_object(seeds / f"knowledge-{edition}.json")
            previous = {
                "v210-6": "knowledge-v210-5",
                "v210-7": "knowledge-v210-6",
                "v210-8": "knowledge-v210-7",
                "v210-9": "knowledge-v210-8",
            }[edition]
            if knowledge.get("previous_edition") != previous or not knowledge.get("profiles"):
                raise IntegrityFailure("Missing profile revision")
            if edition in ("v210-8", "v210-9"):
                from juya.curation_baseline import adopted_baseline, check_inheritance

                parent = previous.removeprefix("knowledge-")
                prior_receipts = root / "curation-evidence" / parent / "receipts.json"
                baseline = adopted_baseline(root / "delivery" / parent, prior_receipts, parent)
                if any(official.get(k) != v for k, v in read_object(prior_receipts).items()):
                    raise IntegrityFailure("Changed inherited receipts")
                check_inheritance(
                    baseline,
                    {
                        key: read_object(seeds / (entry["edition"] + ".json"))
                        for key, entry in group["assets"].items()
                    },
                )
            if edition in ("v210-7", "v210-8", "v210-9"):
                _check_daily_nodes(seeds, official, receipts.parent / "official", edition)
            elif set(official) != {"card", "metadata"}:
                raise IntegrityFailure("Incomplete profile receipts")
            verified = [
                checked_source(official[key], receipts.parent / "official", "knowledge-v210-6")
                for key in ("card", "metadata")
            ]
            if verified != knowledge.get("profile_observations"):
                raise IntegrityFailure("Profile observations do not match their receipts")
        elif set(official) != {"governance", "astra", "voice"}:
            raise IntegrityFailure("Incomplete official receipts")
    return dict(
        edition=edition,
        seeds=hashes,
        external_checked=external.is_dir(),
        receipts_sha256=sha256(receipts.read_bytes()),
        last_official_receipt=max(
            r["accessed_on" if edition in ("v210-6", "v210-7", "v210-8", "v210-9") else "observed_at"]
            for r in official.values()
        ),
    )


def stamp(db: Path) -> tuple[int, int]:
    if any(db.with_name(db.name + s).exists() for s in ("-wal", "-shm", "-journal")):
        raise ValueError("Daily requires a quiescent database without sidecars")
    st = db.stat()
    return st.st_size, st.st_mtime_ns


def inventory(root: Path, c: sqlite3.Connection) -> dict[str, Any]:
    def scalar(sql: str) -> Any:
        return c.execute(sql).fetchone()[0]

    if scalar("pragma user_version") != 6:
        raise ValueError("Expected schema v6")
    timestamp = now()
    today = datetime.fromisoformat(timestamp).astimezone(SHANGHAI).date()
    ctx = Context(today.isoformat(), "retrospective", observed_now=timestamp)
    verified = [e for e in project(root, c, ctx) if "verified" in e["statuses"]]
    orgs = dict(c.execute("select seed_key,id from entities where kind='Organization'"))
    days = {
        date.fromisoformat(r[0])
        for r in c.execute(
            "select distinct issue_date from issues join versions on issues.id=versions.issue_id"
        )
    }
    first = min(days, default=today)
    gaps = [
        (first + timedelta(days=i)).isoformat()
        for i in range((max(days, default=first) - first).days)
        if first + timedelta(days=i) not in days
    ]
    return dict(
        ledger_revision=dataset_revision(c),
        as_of=today.isoformat(),
        total_dates=len(days),
        historical_gaps=gaps,
        by_source=[
            dict(r)
            for r in c.execute("""select source_id,min(issue_date) first,max(issue_date) last,
          count(distinct issue_date) dates from versions join issues on issues.id=versions.issue_id
          group by source_id order by source_id""")
        ],
        last_parse_attempt=dict(row)
        if (row := c.execute("select status,finished_at from parse_runs order by id desc limit 1").fetchone())
        else None,
        news=scalar("select count(*) from news_items"),
        last_archive=scalar("select max(recorded_at) from versions"),
        last_parse=scalar("select max(finished_at) from parse_runs where status='success'"),
        last_evidence=scalar("select max(observed_at) from evidence_documents"),
        reviews=dict(
            c.execute("""select coalesce(d.decision,'unreviewed'),count(*) from event_candidates e
    left join review_decisions d on d.candidate_id=e.id and
    d.sequence=(select max(sequence) from review_decisions where candidate_id=e.id) group by 1""")
        ),
        verified=len(verified),
        organizations={k: sum(orgs.get(k) in e["entity_ids"] for e in verified) for k in ORGANIZATIONS},
        impact_queue=None,
    )


def daily(
    root: Path,
    *,
    start: str | None = None,
    end: str | None = None,
    limit: int = 10,
    refresh: bool = False,
    online: bool = False,
    fixture: Path | None = None,
    target: Path | None = None,
    approve: str | None = None,
) -> dict[str, Any]:
    require_archive(root)
    db = (root / "atlas.sqlite3").resolve()
    before = stamp(db)
    if online and (
        fixture or not target or refresh or start != "2026-12-11" or end != "2026-12-14" or limit != 4
    ):
        raise ValueError("Online scope requires isolated Dec 11-14 window, limit 4, no refresh or fixture")
    if bool(target) != bool(fixture or online) or approve is not None and not target:
        raise ValueError("Simulation needs both --fixture and --target")
    if target:
        workspace_for(target)
        if db.samefile(target / "atlas.sqlite3"):
            raise ValueError("Baseline cannot be a target")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as c:
        c.row_factory = sqlite3.Row
        stats = inventory(root, c)
        observations = source_observations(c, "official")
        last = observations["last_success"] or {}
        catalog = {
            r[0]
            for r in c.execute(
                "select issue_date from catalog_entries where snapshot_id=?", (last.get("snapshot_id"),)
            )
        }
        versions = [
            tuple(r)
            for r in c.execute("""select issue_date,sha256 from versions
        join issues on issues.id=versions.issue_id
        where source_id='official' order by versions.id""")
        ]
        archived = {d for d, _ in versions}
        attempts = dict(
            c.execute("select issue_date,status from fetches where source_id='official' order by id")
        )
        retry = c.execute("""select max(t) from (select retry_at t from resource_observations
        where source_id='official'
        union all select i.retry_at from backfill_items i
        join backfill_batches b on b.id=i.batch_id
        where b.source_id='official')""").fetchone()[0]
    if before != stamp(db):
        raise ValueError("Baseline changed during inspection")
    end = end or stats["as_of"]
    start = start or min(archived | catalog, default=end)
    window = Window("official", start, end, limit, refresh)
    first = date.fromisoformat(start)
    dates = {
        (first + timedelta(days=i)).isoformat() for i in range((date.fromisoformat(end) - first).days + 1)
    }
    missing = dates - archived
    cutoff = max(catalog | archived, default="")
    gaps = {d for d in missing - catalog if d < cutoff}
    from juya.importance_queue import pending

    blocked = bool(retry and retry > now())
    plan = dict(
        format="juya-daily-1",
        online=online,
        request_budget=18 if online else 0,
        authorization="JUYA-V213-001 B1 official 2026-12-11..14 <=4 issues" if online else "offline",
        baseline=str(db),
        baseline_stamp=list(before),
        schema=6,
        stats=stats,
        observations=observations,
        registry=asdict(SOURCES["official"]),
        window=asdict(window),
        archived=sorted(dates & archived),
        versions_sha256=digest_object(versions),
        catalog_missing=sorted(missing & catalog),
        gaps=sorted(gaps),
        unobserved=sorted(missing - catalog - gaps - attempts.keys()),
        attempted_missing={d: attempts[d] for d in sorted(missing & attempts.keys())},
        retry_at=retry,
        blocked=blocked,
        importance_followups=pending(),
        fixture_sha256=load_fixture(fixture)[0] if fixture else None,
        target=str(target.resolve()) if target else None,
        knowledge=frozen_inputs(root),
        steps=["policy", "index", "selection", "archive", "parse", "candidates"],
        separate_approval=["online", "production append", "review", "freeze", "publish"],
    )
    if stamp(db) != before:
        raise ValueError("Baseline changed before approval")
    token = digest_object(plan)
    if approve is None:
        return dict(ok=True, execute=False, approval=token, **plan)
    if approve != token or blocked or not target:
        raise ValueError("Blocked or changed daily plan; review inputs and cooldown")
    report = run_content(
        target, window, online=online, fixture=fixture, daily=dict(plan, id=token[:32], approved=token)
    )
    changes = {}
    for kind in ("robots", "index"):
        if result := report["steps"].get(kind, {}).get("result"):
            check_raw(target, result["sha256"])

    for item in report["steps"].get("archive", {}).get("result", []):
        check_raw(target, item["sha256"], item["size"])
        day = item["date"]
        changes[day] = (
            "duplicate"
            if (day, item["sha256"]) in versions
            else "revision"
            if day in archived
            else "late"
            if day in gaps
            else "new"
        )
    status = report["status"]
    if status == "completed":
        status = (
            "pending_review"
            if (
                set(changes.values()) - {"duplicate"}
                or report["parsed"]["counts"].get("partial")
                or report["steps"]["selection"]["result"]["remaining_after_limit"]
            )
            else "no_change"
        )
    return dict(
        ok=report["ok"],
        execute=True,
        id=report["id"],
        status=status,
        changes=changes,
        parsed=report["parsed"]["counts"],
        retry_at=report.get("retry_at"),
        error=report.get("error"),
    )
