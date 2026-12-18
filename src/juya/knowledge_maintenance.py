"""Compile explicitly reviewed chapter edits using the existing frozen knowledge format."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from filelock import FileLock

from juya.archive import sha256
from juya.content_workspace import (
    IntegrityFailure,
    check_frozen_identity,
    check_raw,
    digest_object,
    read_object,
    save_json,
)
from juya.query import connection
from juya.remote_content import archived_label, legacy_fork_url
from juya.source_index import check_safe, report_id, source_url


def checked_report(
    db: sqlite3.Connection, root: Path, edit: dict[str, Any], raw_files: dict[str, bytes]
) -> str:
    row = db.execute(
        "SELECT n.data_json,i.issue_date,v.sha256,a.size,v.url FROM news_revisions n "
        "JOIN parsed_issues p ON p.id=n.result_id JOIN versions v ON v.id=p.version_id "
        "JOIN issues i ON i.id=p.issue_id JOIN artifacts a ON a.sha256=v.sha256 "
        "WHERE n.item_id=? AND p.id=? AND v.id=? AND p.status IN ('success','partial')",
        (edit["news_id"], edit["parse_id"], edit["archive_version"]),
    ).fetchone()
    if row is None or row["sha256"] != edit["archive_sha256"] or row["issue_date"] != edit["issue_date"]:
        raise IntegrityFailure("Reviewed report version is missing or differs")
    report = json.loads(row["data_json"])
    span = report["span"]
    if row["sha256"] not in raw_files:
        raw_files[row["sha256"]] = check_raw(root, row["sha256"], row["size"])
    start, end = edit["byte_span"]
    original = raw_files[row["sha256"]][start:end]
    original.decode("utf-8", errors="strict")
    if (
        (start, end) != (span["start_byte"], span["end_byte"])
        or sha256(original) != span["sha256"]
        or span["sha256"] != edit["fragment_sha256"]
        or edit["source"]["url"] not in {link["url"] for link in report["links"]}
    ):
        raise IntegrityFailure("Report fragment or cited URL does not match the reviewed input")
    if legacy_fork_url(row["url"]):
        return archived_label(
            report_id(edit["parse_id"], edit["news_id"]), row["issue_date"], "橘鸦日报归档", ""
        )
    return str(report["title"])


def checked_source(source: dict[str, Any], receipts: Path, edition: str) -> dict[str, Any]:
    digest = source["content_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or any(
        source_url(source[key]) != source[key] for key in ("url", "archive_url")
    ):
        raise ValueError("Malformed source fingerprint or URL")
    raw = (receipts / (digest + ".raw")).read_bytes()
    if len(raw) != source["bytes"] or sha256(raw) != digest:
        raise IntegrityFailure("Official observation bytes do not match the reviewed receipt")
    for anchor in source["anchors"]:
        if not anchor or anchor.encode() not in raw:
            raise IntegrityFailure("Reviewed source anchor missing from the verified observation")
    return {
        **{key: value for key, value in source.items() if key not in {"anchors", "bytes"}},
        "index_edition": edition,
        "access_status": "accessed",
        "reading_extent": "公开链接及独立研究解释，原始响应本地归档",
    }


def maintain(
    root: Path, base_path: Path, draft_path: Path, receipts: Path, output: Path, *, execute: bool = False
) -> dict[str, Any]:
    draft = read_object(draft_path)
    knowledge = read_object(base_path)
    base, edition = knowledge["edition"], draft["edition"]
    if (
        draft["format"] != "juya-knowledge-editorial-1"
        or base != draft["previous_edition"]
        or not re.fullmatch(r"knowledge-v[0-9]+-[0-9]+", edition)
        or base == edition
        or output.stem != edition
        or output.resolve() == base_path.resolve()
    ):
        raise ValueError("The edit must name its exact source and distinct target edition")
    check_safe(draft)
    articles = {article["id"]: article for article in knowledge["articles"]}
    research = knowledge["research"]
    reports = {item["report"] for item in research["impact"]}
    changes = []
    raw_files: dict[str, bytes] = {}
    with closing(connection(root)) as db:
        for edit in draft["edits"]:
            candidate = report_id(edit["parse_id"], edit["news_id"])
            article = articles[edit["article"]]
            chapter = next(
                section for section in article["depth"]["chapters"] if section["id"] == edit["chapter"]
            )
            if (
                candidate in reports
                or not edit["text"].strip()
                or digest_object(chapter) != edit["previous_chapter_sha256"]
            ):
                raise ValueError("The edited chapter or report does not match the reviewed base")
            title = checked_report(db, root, edit, raw_files)
            source = checked_source(edit["source"], receipts, edition)
            if source["key"] in {ref["key"] for ref in article["sources"]}:
                raise ValueError("Duplicate source key for edited article")
            article["sources"].append(source)
            chapter["citations"].append(source["key"])
            # Insert at the reviewed position within the section and keep all original blocks.
            index = edit["after_block"]
            if not isinstance(index, int) or not 0 <= index < len(chapter["blocks"]):
                raise ValueError("Invalid paragraph insertion point")
            chapter["blocks"].insert(index + 1, {"type": "paragraph", "text": edit["text"]})
            change = {
                "article": article["id"],
                "chapter": chapter["id"],
                "title": chapter["title"],
                "before": None,
                "after": edit["text"],
                "previous_edition": base,
                "edition": edition,
                "reason": edit["reason"],
                "source": source["url"],
                "source_observed_at": source["accessed_on"],
                "recorded_at": draft["recorded_at"],
                "state": "本地策展修订",
                "timeline": False,
            }
            if source.get("document_date"):
                change["effective_time"] = source["document_date"]
            changes.append(change)
            research["revisions"].append(change)
            research["impact"].append(
                {
                    "report": candidate,
                    "title": title,
                    "issue_date": edit["issue_date"],
                    "article": article["id"],
                    "chapter": chapter["id"],
                    "official": source,
                    "state": "edit",
                    "action": "修订既有章节",
                    "note": edit["reason"],
                }
            )
            reports.add(candidate)
    if not changes:
        return {"ok": True, "status": "no_changes", "edition": base, "changes": []}
    knowledge.update(edition=edition, previous_edition=base)
    check_safe(knowledge)
    check_frozen_identity(output.name, knowledge)
    result = {
        "ok": True,
        "status": "preview",
        "edition": edition,
        "changes": changes,
        "editorial_sha256": digest_object(draft),
        "knowledge_sha256": digest_object(knowledge),
    }
    if execute:
        if not output.parent.is_dir():
            raise ValueError("Select an existing output directory")
        with FileLock(str(output.with_name("." + output.name + ".lock")), timeout=20):
            if output.exists():
                if read_object(output) != knowledge:
                    raise IntegrityFailure(
                        "The target edition already exists with different bytes or content"
                    )
                result["status"] = "reused"
            else:
                save_json(output, knowledge)
                result["status"] = "applied"
    return result
