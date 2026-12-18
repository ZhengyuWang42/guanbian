"""Versioned, reconstructible derived content. Archive identity is never changed."""

import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from juya.archive import locked, now, raw_path, read_db, sha256
from juya.backup import backup, default_destination
from juya.discovery import iso_date
from juya.markdown_parser import PARSER_VERSION, PARSERS, stable_id

DDL = [
    """CREATE TABLE parse_runs (id INTEGER PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES versions(id),
    parser_version TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
    status TEXT NOT NULL, error TEXT, result_id TEXT)""",
    """CREATE TABLE parsed_issues (id TEXT PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES versions(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id), parser_version TEXT NOT NULL, parsed_at TEXT NOT NULL,
    status TEXT NOT NULL, result_hash TEXT NOT NULL, data_json TEXT NOT NULL,
    UNIQUE(version_id,parser_version))""",
    """CREATE TABLE parsed_sections (id TEXT NOT NULL, result_id TEXT NOT NULL REFERENCES parsed_issues(id),
    raw_name TEXT NOT NULL, category TEXT NOT NULL, origin TEXT NOT NULL, data_json TEXT NOT NULL,
    PRIMARY KEY(result_id,id))""",
    """CREATE TABLE news_items (id TEXT PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES versions(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id), start_byte INTEGER NOT NULL,
    UNIQUE(version_id,start_byte))""",
    """CREATE TABLE news_revisions (result_id TEXT NOT NULL REFERENCES parsed_issues(id),
    item_id TEXT NOT NULL REFERENCES news_items(id), section_id TEXT, number INTEGER NOT NULL,
    title TEXT NOT NULL, data_json TEXT NOT NULL, PRIMARY KEY(result_id,item_id),
    FOREIGN KEY(result_id,section_id) REFERENCES parsed_sections(result_id,id))""",
    """CREATE TABLE source_links (id TEXT PRIMARY KEY, result_id TEXT NOT NULL,
    item_id TEXT NOT NULL, url TEXT NOT NULL, role TEXT NOT NULL, start_byte INTEGER NOT NULL,
    end_byte INTEGER NOT NULL,
    FOREIGN KEY(result_id,item_id) REFERENCES news_revisions(result_id,item_id))""",
    """CREATE TABLE content_blocks (id TEXT PRIMARY KEY, result_id TEXT NOT NULL REFERENCES parsed_issues(id),
    ordinal INTEGER NOT NULL, kind TEXT NOT NULL, data_json TEXT NOT NULL, UNIQUE(result_id,ordinal))""",
    "CREATE INDEX news_revision_title ON news_revisions(title)",
]


def migrate_content(root: Path) -> dict[str, Any]:
    conn = read_db(root)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    if version in (3, 4, 5, 6):
        return {"ok": True, "status": "already_current", "schema_version": version}
    if version != 2:
        raise ValueError("Run juya migrate for v2 before juya migrate-content")
    destination = default_destination()
    backup(root, destination)
    with locked(root):
        conn = sqlite3.connect(root / "atlas.sqlite3")
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Schema changed during migration")
            for statement in DDL:
                conn.execute(statement)
            conn.execute("PRAGMA user_version=3")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    return {"ok": True, "schema_version": 3, "backup": str(destination.resolve())}


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def select_versions(
    root: Path,
    date: str | None = None,
    source: str | None = None,
    limit: int | None = None,
    *,
    version_ids: tuple[int, ...] | None = None,
) -> list[dict[str, Any]]:
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    if date is not None:
        iso_date(date)
    conn = read_db(root)
    try:
        selection = (
            "" if version_ids is None else " WHERE v.id IN (" + ",".join("?" for _ in version_ids) + ")"
        )
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT v.*,i.issue_date FROM versions v JOIN issues i ON i.id=v.issue_id "
                + selection
                + " ORDER BY i.issue_date,v.id",
                version_ids or (),
            )
            if (date is None or r["issue_date"] == date) and (source is None or r["source_id"] == source)
        ]
        return rows if limit is None else rows[:limit]
    finally:
        conn.close()


def parse_archive(
    root: Path,
    *,
    date: str | None = None,
    source: str | None = None,
    limit: int | None = None,
    parser_version: str = PARSER_VERSION,
    execute: bool = False,
    version_ids: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    if parser_version not in PARSERS:
        raise ValueError("Unknown parser version; install registered implementation, not a free-form label")
    rows = select_versions(root, date, source, limit, version_ids=version_ids)
    if date and not rows:
        raise ValueError("No archived version for requested date")
    report: dict[str, Any] = {"parser_version": parser_version, "execute": execute, "results": []}
    with locked(root):
        conn = sqlite3.connect(root / "atlas.sqlite3") if execute else read_db(root)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if execute and conn.execute("PRAGMA user_version").fetchone()[0] not in (3, 4, 5, 6):
                raise ValueError("Run explicit juya migrate-content before storing parse results")
            for row in rows:
                started = now()
                result_id = stable_id("parse", row["id"], parser_version)
                try:
                    body = raw_path(root, row["sha256"]).read_bytes()
                    if sha256(body) != row["sha256"]:
                        raise ValueError("Raw artifact hash mismatch")
                    result = PARSERS[parser_version](body, row["id"], row["issue_id"], row["issue_date"])
                    payload = encode(result)
                    digest = sha256(payload.encode("utf-8"))
                    status = result["status"]
                    unchanged = False
                    if execute:
                        old = conn.execute(
                            "SELECT result_hash FROM parsed_issues WHERE id=?", (result_id,)
                        ).fetchone()
                        if old and old[0] != digest:
                            raise ValueError("Parser output changed without version bump; refusing overwrite")
                        unchanged = old is not None
                        with conn:
                            if not old:
                                conn.execute(
                                    "INSERT INTO parsed_issues VALUES (?,?,?,?,?,?,?,?)",
                                    (
                                        result_id,
                                        row["id"],
                                        row["issue_id"],
                                        parser_version,
                                        now(),
                                        status,
                                        digest,
                                        payload,
                                    ),
                                )
                                for section in result["sections"]:
                                    conn.execute(
                                        "INSERT INTO parsed_sections VALUES (?,?,?,?,?,?)",
                                        (
                                            section["id"],
                                            result_id,
                                            section["raw_name"],
                                            section["category"],
                                            section["origin"],
                                            encode(section),
                                        ),
                                    )
                                for item in result["items"]:
                                    conn.execute(
                                        "INSERT OR IGNORE INTO news_items VALUES (?,?,?,?)",
                                        (item["id"], row["id"], row["issue_id"], item["span"]["start_byte"]),
                                    )
                                    conn.execute(
                                        "INSERT INTO news_revisions VALUES (?,?,?,?,?,?)",
                                        (
                                            result_id,
                                            item["id"],
                                            item["section_id"],
                                            item["number"],
                                            item["title"],
                                            encode(item),
                                        ),
                                    )
                                    for n, link in enumerate(item["links"]):
                                        conn.execute(
                                            "INSERT INTO source_links VALUES (?,?,?,?,?,?,?)",
                                            (
                                                stable_id(result_id, item["id"], n),
                                                result_id,
                                                item["id"],
                                                link["url"],
                                                link["role"],
                                                link["start_byte"],
                                                link["end_byte"],
                                            ),
                                        )
                                for n, block in enumerate(result["blocks"]):
                                    conn.execute(
                                        "INSERT INTO content_blocks VALUES (?,?,?,?,?)",
                                        (
                                            stable_id(result_id, "block", n),
                                            result_id,
                                            n,
                                            block["kind"],
                                            encode(block),
                                        ),
                                    )
                            conn.execute(
                                "INSERT INTO parse_runs(version_id,parser_version,started_at,finished_at,"
                                "status,error,result_id) VALUES (?,?,?,?,?,?,?)",
                                (
                                    row["id"],
                                    parser_version,
                                    started,
                                    now(),
                                    "unchanged" if unchanged else status,
                                    "no reliable news items" if status == "failed" else None,
                                    result_id,
                                ),
                            )
                    report["results"].append(
                        {
                            "version_id": row["id"],
                            "date": row["issue_date"],
                            "status": status,
                            "unchanged": unchanged,
                            "sections": len(result["sections"]),
                            "news": len(result["items"]),
                            "warnings": dict(Counter(result["warnings"])),
                            "overview_duplicates_removed": result["overview_duplicates_removed"],
                            "with_source_links": sum(
                                any(link["role"] != "asset" for link in i["links"]) for i in result["items"]
                            ),
                            "unresolved_blocks": sum(b["kind"] == "unresolved" for b in result["blocks"]),
                        }
                    )
                except (OSError, ValueError, UnicodeError, sqlite3.Error, KeyError, TypeError) as exc:
                    conn.rollback()
                    if execute:
                        with conn:
                            conn.execute(
                                "INSERT INTO parse_runs(version_id,parser_version,started_at,finished_at,"
                                "status,error) VALUES (?,?,?,?,?,?)",
                                (row["id"], parser_version, started, now(), "failed", str(exc)),
                            )
                    report["results"].append(
                        {
                            "version_id": row["id"],
                            "date": row["issue_date"],
                            "status": "failed",
                            "error": str(exc),
                        }
                    )
        finally:
            conn.close()
    report["counts"] = dict(Counter(r["status"] for r in report["results"]))
    report["ok"] = not report["counts"].get("failed", 0)
    return report


def parse_status(root: Path, parser_version: str = PARSER_VERSION) -> dict[str, Any]:
    conn = read_db(root)
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] not in (3, 4, 5, 6):
            return {"parsed_versions": 0, "needs_migration": True}
        rows = conn.execute(
            "SELECT * FROM parsed_issues WHERE parser_version=?", (parser_version,)
        ).fetchall()
        data = [json.loads(r["data_json"]) for r in rows]
        items = [i for d in data for i in d["items"]]
        with_links = sum(any(link["role"] != "asset" for link in i["links"]) for i in items)
        return {
            "parser_version": parser_version,
            "archived_versions": conn.execute("SELECT count(*) FROM versions").fetchone()[0],
            "unparsed_versions": conn.execute(
                "SELECT count(*) FROM versions v WHERE NOT EXISTS "
                "(SELECT 1 FROM parsed_issues p WHERE p.version_id=v.id AND p.parser_version=?)",
                (parser_version,),
            ).fetchone()[0],
            "parsed_versions": len(rows),
            "status_counts": dict(Counter(r["status"] for r in rows)),
            "news": len(items),
            "sections": sum(len(d["sections"]) for d in data),
            "body_or_inherited_sections": sum(
                sum(
                    s["origin"] == ("overview" if d["template"] == "legacy" else "body")
                    for s in d["sections"]
                )
                for d in data
            ),
            "source_link_occurrences": sum(
                sum(link["role"] != "asset" for link in i["links"]) for i in items
            ),
            "news_with_source_links": with_links,
            "source_link_ratio": with_links / len(items) if items else None,
            "warnings": dict(Counter(w for d in data for w in d["warnings"])),
            "overview_duplicates_removed": sum(d["overview_duplicates_removed"] for d in data),
            "unresolved_blocks": sum(sum(b["kind"] == "unresolved" for b in d["blocks"]) for d in data),
            "runs": dict(
                conn.execute(
                    "SELECT status,count(*) FROM parse_runs WHERE parser_version=? GROUP BY status",
                    (parser_version,),
                ).fetchall()
            ),
        }
    finally:
        conn.close()


def news_detail(root: Path, item_id: str, parser_version: str = PARSER_VERSION) -> dict[str, Any]:
    conn = read_db(root)
    try:
        row = conn.execute(
            "SELECT r.data_json,p.parsed_at,p.parser_version,v.sha256,v.source_id,v.url "
            "FROM news_revisions r JOIN parsed_issues p ON p.id=r.result_id "
            "JOIN versions v ON v.id=p.version_id WHERE r.item_id=? AND p.parser_version=?",
            (item_id, parser_version),
        ).fetchone()
        if row is None:
            raise ValueError("News revision not found")
        result = dict(row)
        if sha256(raw_path(root, result["sha256"]).read_bytes()) != result["sha256"]:
            raise ValueError("Raw artifact hash mismatch; refusing unverified news anchors")
        result["news"] = json.loads(result.pop("data_json"))
        result["artifact_path"] = str(raw_path(root, result["sha256"]).resolve())
        return result
    finally:
        conn.close()


def news_list(
    root: Path,
    *,
    date: str | None = None,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
    parser_version: str = PARSER_VERSION,
) -> dict[str, Any]:
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError("limit must be 1..500 and offset nonnegative")
    if date:
        iso_date(date)
    conn = read_db(root)
    try:
        rows = conn.execute(
            "SELECT r.item_id,r.number,r.title,r.data_json,p.parser_version,v.source_id,i.issue_date "
            "FROM news_revisions r JOIN parsed_issues p ON p.id=r.result_id "
            "JOIN versions v ON v.id=p.version_id JOIN issues i ON i.id=v.issue_id "
            "WHERE p.parser_version=? ORDER BY i.issue_date,v.id,r.number,r.item_id",
            (parser_version,),
        )
        selected = []
        for row in rows:
            data = json.loads(row["data_json"])
            if (date and row["issue_date"] != date) or (category and data["category"] != category):
                continue
            selected.append(
                {
                    "id": row["item_id"],
                    "date": row["issue_date"],
                    "source": row["source_id"],
                    "number": row["number"],
                    "title": row["title"],
                    "category": data["category"],
                    "raw_section": data["raw_section"],
                    "quality": data["quality"],
                }
            )
        return {"total": len(selected), "offset": offset, "items": selected[offset : offset + limit]}
    finally:
        conn.close()
