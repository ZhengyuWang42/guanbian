"""JSON CLI, stdout for results and nonzero exit status on failure."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from filelock import Timeout
from sqlalchemy.exc import SQLAlchemyError

from juya.archive import coverage, locked, observations, verify
from juya.audit import audit
from juya.backfill import batch_report, execute, preview
from juya.backup import backup, default_destination, restore
from juya.catalog_db import migrate
from juya.content_cli import add_content_cli, content_command
from juya.content_update import ContentInterrupted
from juya.discovery import POLICY_URLS
from juya.evolution import (
    event_detail,
    event_evidence,
    import_events,
    list_entities,
    migrate_events,
    state_at,
)
from juya.markdown_parser import PARSER_VERSION
from juya.parsing import migrate_content, news_detail, news_list, parse_archive, parse_status
from juya.paths import data_root, require_archive
from juya.relations import relations_at
from juya.resources import fetch_resource, policy_report
from juya.review import discover_candidates, migrate_review, queue, record_reviews
from juya.sources import SOURCES
from juya.sync import sync


def main() -> int:
    parser = argparse.ArgumentParser(prog="juya", description="Juya M0-A local source archive")
    parser.add_argument("--data-dir", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    add_content_cli(commands)
    commands.add_parser("migrate-mvp", help="Back up v5 and explicitly add M2 schema v6")
    mvp_import = commands.add_parser("mvp-decisions", help="Audited serving/identity/conflict decisions")
    mvp_import.add_argument("--file", type=Path, required=True)
    mvp_import.add_argument("--execute", action="store_true")
    rebuild_parser = commands.add_parser("rebuild", help="Offline checked query projection to a new file")
    rebuild_parser.add_argument("--to", type=Path, required=True)
    rebuild_parser.add_argument("--valid-at", required=True)
    rebuild_parser.add_argument("--recorded-at", required=True)
    rebuild_parser.add_argument("--mode", choices=("as_known", "retrospective"), default="as_known")
    commands.add_parser("migrate-review", help="Back up v4 and add review/relationship schema v5")
    discover = commands.add_parser("candidate-discover", help="Rule candidates only; preview by default")
    for name in ("organization", "news-id", "start", "end", "section", "quality", "event-type"):
        discover.add_argument("--" + name)
    discover.add_argument("--has-links", choices=("yes", "no"))
    discover.add_argument("--linked", choices=("yes", "no"))
    discover.add_argument("--limit", type=int, default=40)
    discover.add_argument("--execute", action="store_true")
    candidates = commands.add_parser("candidates", help="Review queue with full decision history")
    candidates.add_argument("--id")
    candidates.add_argument("--status")
    reviewing = commands.add_parser("review", help="Append explicit decisions, preview by default")
    reviewing.add_argument("--file", type=Path, required=True)
    reviewing.add_argument("--execute", action="store_true")
    relations = commands.add_parser("relations", help="Three-time evidence-backed relationship view")
    relations.add_argument("--entity", required=True)
    relations.add_argument("--valid-at", required=True)
    relations.add_argument("--known-at")
    relations.add_argument("--recorded-at")
    relations.add_argument("--mode", choices=("as_known", "retrospective"), default="as_known")
    commands.add_parser("migrate-events", help="Back up v3 and add M1-A ledger schema v4")
    importing = commands.add_parser("import-events", help="Validate explicit reviewed seed; default preview")
    importing.add_argument("--file", type=Path, required=True)
    importing.add_argument("--document-root", type=Path, default=Path("."))
    importing.add_argument("--execute", action="store_true")
    entities = commands.add_parser("entities")
    entities.add_argument("--name")
    entity = commands.add_parser("entity")
    entity.add_argument("--id", required=True)
    event_list = commands.add_parser("events")
    event_list.add_argument("--entity")
    event = commands.add_parser("event")
    event.add_argument("--id", required=True)
    evidence = commands.add_parser("evidence")
    evidence.add_argument("--event", required=True)
    state = commands.add_parser("state")
    state.add_argument("--entity", required=True)
    state.add_argument("--valid-at", required=True)
    state.add_argument("--known-at")
    state.add_argument("--recorded-at")
    state.add_argument("--mode", choices=("as_known", "retrospective"), default="as_known")
    commands.add_parser("migrate-content", help="Back up v2 and add derived content schema v3")
    for name in ("parse", "reparse"):
        parsing = commands.add_parser(name, help="Offline parse; dry-run unless --execute")
        selection = parsing.add_mutually_exclusive_group(required=name == "parse")
        selection.add_argument("--date")
        selection.add_argument("--source", choices=SOURCES)
        selection.add_argument("--all", action="store_true")
        parsing.add_argument("--limit", type=int)
        parsing.add_argument("--parser-version", default=PARSER_VERSION, required=name == "reparse")
        mode = parsing.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true")
        mode.add_argument("--execute", action="store_true")
    status_parser = commands.add_parser("parse-status")
    status_parser.add_argument("--parser-version", default=PARSER_VERSION)
    news_parser = commands.add_parser("news", help="Resolve a news ID to raw spans and source links")
    news_parser.add_argument("--id", required=True)
    news_parser.add_argument("--parser-version", default=PARSER_VERSION)
    listing = commands.add_parser("news-list", help="List stable news IDs by issue date/category")
    listing.add_argument("--date")
    listing.add_argument("--category")
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)
    listing.add_argument("--parser-version", default=PARSER_VERSION)
    fetching = commands.add_parser("sync", help="Fetch one explicitly supported real sample")
    fetching.add_argument("--source", choices=SOURCES, required=True)
    fetching.add_argument("--date", required=True)
    commands.add_parser("verify", help="Verify all local hashes and database references")
    auditing = commands.add_parser("coverage", help="Audit indexed/downloaded/unknown dates")
    auditing.add_argument("--start")
    auditing.add_argument("--end")
    auditing.add_argument("--source", choices=SOURCES)
    auditing.add_argument("--details", action="store_true")
    migrating = commands.add_parser("migrate", help="Back up v1 and explicitly add M0-B catalog tables")
    for initializer in (fetching, migrating):
        initializer.add_argument("--initialize", action="store_true", help="Allow creating a new archive")
    discovering = commands.add_parser("discover", help="Archive and parse a source index")
    discovering.add_argument("--source", choices=SOURCES, required=True)
    discovering.add_argument("--rss", action="store_true")
    policies = commands.add_parser("policies", help="Archive source policy/license documents")
    policies.add_argument("--source", choices=SOURCES, required=True)
    policies.add_argument("--show", action="store_true")
    filling = commands.add_parser("backfill", help="Preview bounded batch; --execute downloads")
    filling.add_argument("--source", choices=SOURCES)
    filling.add_argument("--start")
    filling.add_argument("--end")
    filling.add_argument("--limit", type=int, default=5)
    filling.add_argument("--refresh", action="store_true")
    filling.add_argument("--execute", action="store_true")
    filling.add_argument("--resume")
    filling.add_argument("--show")
    commands.add_parser("fetches", help="Query every fetch attempt, including failures")
    saving = commands.add_parser("backup", help="Create a new, verified local snapshot")
    saving.add_argument("--to", type=Path)
    recovering = commands.add_parser("restore", help="Restore only to a nonexistent directory")
    recovering.add_argument("--from", dest="snapshot", type=Path, required=True)
    recovering.add_argument("--to", type=Path, required=True)
    args = parser.parse_args()
    try:
        configured = args.data_dir is not None or "JUYA_DATA_DIR" in os.environ
        uses_archive = args.command != "restore" and not (
            args.command == "update-content"
            and (args.action in {"sandbox", "observe"} or (args.action == "maintain" and args.atlas))
        )
        if args.command == "update-content" and args.action == "daily" and not configured:
            raise ValueError("Set JUYA_DATA_DIR or --data-dir for daily")
        if uses_archive:
            args.data_dir = data_root(args.data_dir)
            if configured and args.command != "sync" and not (args.command == "migrate" and args.initialize):
                require_archive(args.data_dir)
        if args.command == "update-content":
            result = content_command(args)
        elif args.command == "migrate-review":
            result = migrate_review(args.data_dir)
        elif args.command == "candidate-discover":
            result = discover_candidates(
                args.data_dir,
                organization=args.organization,
                news_id=args.news_id,
                start=args.start,
                end=args.end,
                section=args.section,
                quality=args.quality,
                event_type=args.event_type,
                has_links=None if args.has_links is None else args.has_links == "yes",
                linked=None if args.linked is None else args.linked == "yes",
                limit=args.limit,
                execute=args.execute,
            )
        elif args.command == "migrate-mvp":
            from juya.mvp import migrate_mvp

            result = migrate_mvp(args.data_dir)
        elif args.command == "mvp-decisions":
            from juya.mvp import append_decisions

            result = append_decisions(
                args.data_dir, json.loads(args.file.read_text(encoding="utf-8")), execute=args.execute
            )
        elif args.command == "rebuild":
            from juya.mvp import rebuild
            from juya.query import Context

            result = rebuild(
                args.data_dir, args.to, Context(args.valid_at, args.mode, args.recorded_at, args.recorded_at)
            )
        elif args.command == "candidates":
            result = queue(args.data_dir, candidate_id=args.id, status=args.status)
        elif args.command == "review":
            result = record_reviews(
                args.data_dir, json.loads(args.file.read_text(encoding="utf-8")), execute=args.execute
            )
        elif args.command == "relations":
            result = relations_at(
                args.data_dir,
                args.entity,
                args.valid_at,
                known_at=args.known_at,
                recorded_at=args.recorded_at,
                mode=args.mode,
            )
        elif args.command == "migrate-events":
            result = migrate_events(args.data_dir)
        elif args.command == "import-events":
            if not args.document_root.is_dir():
                raise ValueError("--document-root must be an existing directory")
            result = import_events(
                args.data_dir,
                json.loads(args.file.read_text(encoding="utf-8")),
                execute=args.execute,
                document_root=args.document_root,
            )
        elif args.command in {"entities", "entity"}:
            result = list_entities(args.data_dir, args.name if args.command == "entities" else None)
            if args.command == "entity":
                result["entities"] = [e for e in result["entities"] if e["id"] == args.id]
                if not result["entities"]:
                    raise ValueError("Entity not found")
        elif args.command in {"events", "event"}:
            result = event_detail(args.data_dir, args.id if args.command == "event" else None)
            if args.command == "events" and args.entity:
                from juya.evolution import identity

                result["revisions"] = [
                    r
                    for r in result["revisions"]
                    if any(identity("entity", s["entity"]) == args.entity for s in r["subjects"])
                ]
        elif args.command == "evidence":
            result = event_evidence(args.data_dir, args.event)
        elif args.command == "state":
            result = state_at(
                args.data_dir,
                args.entity,
                args.valid_at,
                known_at=args.known_at,
                recorded_at=args.recorded_at,
                mode=args.mode,
            )
        elif args.command == "migrate-content":
            result = migrate_content(args.data_dir)
        elif args.command in {"parse", "reparse"}:
            result = parse_archive(
                args.data_dir,
                date=args.date,
                source=args.source,
                limit=args.limit,
                parser_version=args.parser_version,
                execute=args.execute,
            )
        elif args.command == "parse-status":
            result = parse_status(args.data_dir, args.parser_version)
        elif args.command == "news":
            result = news_detail(args.data_dir, args.id, args.parser_version)
        elif args.command == "news-list":
            result = news_list(
                args.data_dir,
                date=args.date,
                category=args.category,
                limit=args.limit,
                offset=args.offset,
                parser_version=args.parser_version,
            )
        elif args.command == "migrate":
            result = migrate(args.data_dir)
        elif args.command == "discover":
            result = fetch_resource(args.data_dir, args.source, "rss" if args.rss else "index")
        elif args.command == "policies":
            if not args.show:
                for kind in POLICY_URLS[args.source]:
                    fetch_resource(args.data_dir, args.source, kind)
            result = policy_report(args.data_dir, args.source)
        elif args.command == "backfill":
            if args.resume or args.show:
                if args.source or args.start or args.end or args.refresh or (args.resume and args.show):
                    raise ValueError("Resume/show cannot change frozen batch selection")
                if args.show:
                    result = batch_report(args.data_dir, args.show)
                elif args.execute:
                    result = execute(args.data_dir, resume=args.resume)
                else:
                    raise ValueError("Resuming downloads requires --execute")
            else:
                if not (args.source and args.start and args.end):
                    raise ValueError("Backfill requires --source, --start and --end")
                result = preview(args.data_dir, args.source, args.start, args.end, args.limit, args.refresh)
                if args.execute:
                    result = execute(args.data_dir, result)
        elif args.command == "sync":
            result = sync(args.data_dir, args.source, args.date, initialize=args.initialize or not configured)
        elif args.command == "backup":
            result = backup(args.data_dir, args.to or default_destination())
        elif args.command == "restore":
            result = restore(args.snapshot, args.to)
        else:
            with locked(args.data_dir):
                if args.command == "verify":
                    result = verify(args.data_dir)
                elif args.command == "coverage":
                    if args.start or args.end:
                        if not (args.start and args.end):
                            raise ValueError("Coverage requires both --start and --end")
                        result = audit(
                            args.data_dir, args.start, args.end, source=args.source, details=args.details
                        )
                    else:
                        if args.source or args.details:
                            raise ValueError("Filtered coverage requires --start and --end")
                        result = coverage(args.data_dir)
                else:
                    result = {"fetches": observations(args.data_dir)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok", True) else 1
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, SQLAlchemyError, Timeout) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except ContentInterrupted as exc:
        print(
            json.dumps({"ok": False, "error": "Interrupted; resume the existing run", "run_id": exc.run_id}),
            file=sys.stderr,
        )
        return 130
    except KeyboardInterrupt:
        print('{"ok": false, "error": "Interrupted; inspect juya fetches before retry"}', file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
