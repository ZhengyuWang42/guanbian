"""Explicit operator entry points for content lifecycle runs and releases."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace, _SubParsersAction
from pathlib import Path
from typing import Any

from juya.content_update import Window, load_fixture, plan_run, read_run, run_content
from juya.content_workspace import sandbox
from juya.knowledge_maintenance import maintain
from juya.markdown_parser import PARSER_VERSION
from juya.milestone_maintenance import curate
from juya.official_observations import observe
from juya.publication import load_publication, publish, rollback
from juya.sources import SOURCES
from juya.verified_increment import append_verified


def add_content_cli(commands: _SubParsersAction[ArgumentParser]) -> None:
    update = commands.add_parser("update-content", help="Preview and run the scoped content lifecycle")
    actions = update.add_subparsers(dest="action", required=True)
    day = actions.add_parser("daily", help="Plan coverage or approve a scoped online or offline run")
    day.add_argument("--start")
    day.add_argument("--end")
    day.add_argument("--limit", type=int, default=10)
    day.add_argument("--refresh", action="store_true")
    day.add_argument("--online", action="store_true")
    day.add_argument("--plan-file", type=Path)
    day.add_argument("--fixture", type=Path)
    day.add_argument("--target", type=Path)
    day.add_argument("--approve", help="Exact daily plan digest")
    create = actions.add_parser("sandbox", help="Initialize a fresh UUID workspace with the existing schema")
    create.add_argument("--execute", action="store_true")
    create.add_argument(
        "--from", dest="snapshot", type=Path, help="Restore a verified v6 snapshot to a new target"
    )
    run = actions.add_parser(
        "run", help="Plan from a saved complete index, or acquire an approved bounded batch"
    )
    run.add_argument("--source", choices=SOURCES, required=True)
    run.add_argument("--start", required=True)
    run.add_argument("--end", required=True)
    run.add_argument("--limit", type=int, required=True)
    run.add_argument("--refresh", action="store_true")
    run.add_argument("--rss", action="store_true")
    run.add_argument("--parser-version", default=PARSER_VERSION)
    resume = actions.add_parser("resume", help="Use the original run ID and input scope")
    resume.add_argument("--run-id", required=True)
    for action in (run, resume):
        action.add_argument("--execute", action="store_true")
        input_mode = action.add_mutually_exclusive_group()
        input_mode.add_argument("--fixture", type=Path)
        input_mode.add_argument(
            "--online", action="store_true", help="Requires separate authorization before use"
        )
    report = actions.add_parser("report", help="Read the durable batch report")
    report.add_argument("--run-id", required=True)
    editorial = actions.add_parser(
        "maintain", help="Preview or compile reviewed chapter edits into a frozen edition"
    )
    for name in ("base", "draft", "source-bytes", "output", "atlas"):
        editorial.add_argument("--" + name, type=Path, required=name in {"draft", "output"})
    editorial.add_argument("--execute", action="store_true")
    observe_sources = actions.add_parser(
        "observe", help="Preview or preserve a bounded set of official documents"
    )
    for name in ("targets", "source-bytes", "receipts"):
        observe_sources.add_argument("--" + name, type=Path, required=True)
    observe_sources.add_argument("--prior", type=Path)
    observe_sources.add_argument("--execute", action="store_true")
    append = actions.add_parser("append", help="Preview or replay checked isolated official bytes")
    append.add_argument("--run-id", required=True)
    append.add_argument("--isolation", type=Path, required=True)
    append.add_argument("--receipt", type=Path, required=True)
    append.add_argument("--backup", type=Path)
    append.add_argument("--execute", action="store_true")
    release = actions.add_parser("release", help="Read a verified active or historical publication")
    release.add_argument("--release-id")
    publishing = actions.add_parser(
        "publish", help="Preview intent or activate the approved atlas/index pair"
    )
    publishing.add_argument("--run-id", required=True)
    publishing.add_argument("--draft", type=Path, required=True)
    restore = actions.add_parser("rollback", help="Preview or restore a previously verified release pair")
    restore.add_argument("--release-id", required=True)
    for action in (publishing, restore):
        action.add_argument("--approval", type=Path)
        action.add_argument("--execute", action="store_true")


def content_command(args: Namespace) -> dict[str, Any]:
    root = args.data_dir
    if args.action == "daily":
        from juya.daily import daily

        if args.plan_file and args.approve:
            raise ValueError("Save the plan before approval")
        result = daily(
            root,
            online=args.online,
            start=args.start,
            end=args.end,
            limit=args.limit,
            refresh=args.refresh,
            fixture=args.fixture,
            target=args.target,
            approve=args.approve,
        )
        if args.plan_file:
            from juya.content_workspace import save_json
            from juya.paths import report_root

            if not args.plan_file.resolve().is_relative_to(report_root().resolve()):
                raise ValueError("Plan file must be under JUYA_REPORT_DIR")
            save_json(args.plan_file, result)
        return result
    if args.action == "sandbox":
        return (
            sandbox(snapshot=args.snapshot)
            if args.execute
            else {
                "ok": True,
                "execute": False,
                "parent": "data/test-runs",
                "restore_requested": bool(args.snapshot),
            }
        )
    if args.action == "run":
        window = Window(
            args.source, args.start, args.end, args.limit, args.refresh, args.rss, args.parser_version
        )
        if args.execute:
            return run_content(root, window, fixture=args.fixture, online=args.online)
        plan = plan_run(root, window)
        if args.fixture:
            plan["fixture_sha256"] = load_fixture(args.fixture)[0]
        return plan
    if args.action in {"resume", "report"}:
        if args.action == "resume" and args.execute:
            return run_content(root, fixture=args.fixture, online=args.online, resume=args.run_id)
        return {"ok": True, "execute": False, "run": read_run(root, args.run_id)}
    if args.action == "publish":
        return publish(root, args.run_id, args.draft, approval_path=args.approval, execute=args.execute)
    if args.action == "maintain":
        if args.atlas:
            if args.base is None:
                raise ValueError("Supply the reviewed chapter edition with --base")
            return curate(
                args.atlas,
                args.draft,
                args.base,
                args.output,
                receipts=args.source_bytes,
                execute=args.execute,
            )
        if args.base is None or args.source_bytes is None:
            raise ValueError("Chapter edits require --base and --source-bytes")
        return maintain(root, args.base, args.draft, args.source_bytes, args.output, execute=args.execute)
    if args.action == "observe":
        return observe(args.targets, args.source_bytes, args.receipts, prior=args.prior, execute=args.execute)
    if args.action == "append":
        return append_verified(
            root, args.isolation, args.run_id, args.receipt, args.backup, execute=args.execute
        )
    if args.action == "rollback":
        return rollback(root, args.release_id, approval_path=args.approval, execute=args.execute)
    release = load_publication(root, args.release_id)
    assert release is not None
    return {"ok": True, "execute": False, **release.metadata, "manifest": release.manifest}
