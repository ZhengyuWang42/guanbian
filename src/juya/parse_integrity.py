"""Validate derived projections and byte anchors without requiring old parser code."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from juya.archive import raw_path, sha256
from juya.markdown_parser import stable_id


def content_errors(
    root: Path, conn: sqlite3.Connection, *, parse_ids: tuple[str, ...] | None = None
) -> list[str]:
    errors: list[str] = []
    selection = "" if parse_ids is None else " WHERE p.id IN (" + ",".join("?" for _ in parse_ids) + ")"
    for row in conn.execute(
        "SELECT p.*,v.sha256,v.issue_id AS original_issue FROM parsed_issues p "
        "JOIN versions v ON v.id=p.version_id" + selection,
        parse_ids or (),
    ):
        try:
            data = json.loads(row["data_json"])
            body = raw_path(root, row["sha256"]).read_bytes()
            if (
                sha256(body) != row["sha256"]
                or sha256(row["data_json"].encode()) != row["result_hash"]
                or row["issue_id"] != row["original_issue"]
            ):
                raise ValueError("result hash/issue mismatch")

            def check_span(span: dict[str, Any], body: bytes = body) -> None:
                a, b = span["start_byte"], span["end_byte"]
                if (
                    not 0 <= a <= b <= len(body)
                    or body[a:b].decode() != span["raw"]
                    or sha256(body[a:b]) != span["sha256"]
                ):
                    raise ValueError("byte anchor mismatch")
                first = len(body[:a].decode().splitlines()) + 1
                last = first + len(body[a:b].decode().splitlines()) - 1
                if span["start_line"] != first or span["end_line"] != last:
                    raise ValueError("line anchor mismatch")

            cursor = 0
            for block in data["blocks"]:
                check_span(block["span"])
                if block["span"]["start_byte"] != cursor:
                    raise ValueError("non-contiguous raw partition")
                cursor = block["span"]["end_byte"]
            if cursor != len(body):
                raise ValueError("raw partition incomplete")
            actual_blocks = [
                json.loads(r[0])
                for r in conn.execute(
                    "SELECT data_json FROM content_blocks WHERE result_id=? ORDER BY ordinal", (row["id"],)
                )
            ]
            if actual_blocks != data["blocks"]:
                raise ValueError("block projection mismatch")
            sections = {s["id"]: s for s in data["sections"]}
            actual_sections = {
                r["id"]: json.loads(r["data_json"])
                for r in conn.execute("SELECT * FROM parsed_sections WHERE result_id=?", (row["id"],))
            }
            if actual_sections != sections:
                raise ValueError("section projection mismatch")
            for stored in conn.execute("SELECT * FROM parsed_sections WHERE result_id=?", (row["id"],)):
                expected = sections[stored["id"]]
                if any(stored[key] != expected[key] for key in ("raw_name", "category", "origin")):
                    raise ValueError("section query columns mismatch")
            for section in data["sections"]:
                check_span(section["heading"])
            actual_items = {
                r["item_id"]: json.loads(r["data_json"])
                for r in conn.execute("SELECT * FROM news_revisions WHERE result_id=?", (row["id"],))
            }
            if actual_items != {i["id"]: i for i in data["items"]}:
                raise ValueError("news projection mismatch")
            for stored in conn.execute("SELECT * FROM news_revisions WHERE result_id=?", (row["id"],)):
                expected = actual_items[stored["item_id"]]
                if any(stored[key] != expected[key] for key in ("section_id", "number", "title")):
                    raise ValueError("news query columns mismatch")
            for item in data["items"]:
                if item["issue_id"] != row["issue_id"] or item["version_id"] != row["version_id"]:
                    raise ValueError("news source identity mismatch")
                identity = conn.execute("SELECT * FROM news_items WHERE id=?", (item["id"],)).fetchone()
                if (
                    identity is None
                    or identity["version_id"] != row["version_id"]
                    or identity["issue_id"] != row["issue_id"]
                    or identity["start_byte"] != item["span"]["start_byte"]
                    or item["id"] != stable_id(row["version_id"], "news", item["span"]["start_byte"])
                ):
                    raise ValueError("stable news identity mismatch")
                for key in ("heading", "summary", "body", "span"):
                    if item[key] is not None:
                        check_span(item[key])
                segments = [item["heading"], *([item["summary"]] if item["summary"] else []), item["body"]]
                cursor = item["span"]["start_byte"]
                for segment in segments:
                    if segment["start_byte"] != cursor:
                        raise ValueError("news subspans not contiguous")
                    cursor = segment["end_byte"]
                if cursor != item["span"]["end_byte"]:
                    raise ValueError("news subspans incomplete")
                links = [
                    (link["url"], link["role"], link["start_byte"], link["end_byte"])
                    for link in item["links"]
                ]
                actual = [
                    tuple(r)
                    for r in conn.execute(
                        "SELECT url,role,start_byte,end_byte FROM source_links "
                        "WHERE result_id=? AND item_id=? ORDER BY start_byte",
                        (row["id"], item["id"]),
                    )
                ]
                if actual != sorted(links, key=lambda link: link[2]):
                    raise ValueError("link projection mismatch")
                for url, _, a, b in links:
                    if not 0 <= a < b <= len(body) or body[a:b].decode() != url:
                        raise ValueError("source URL anchor mismatch")
            for overview in data["overviews"]:
                check_span(overview["span"])
        except (ValueError, KeyError, TypeError, OSError) as exc:
            errors.append(f"Parse {row['id']}: {exc}")
    return errors
