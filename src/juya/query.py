"""Read-only temporal projection. No current names are substituted into historical facts."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from juya.archive import now, raw_path, read_db
from juya.evolution import validate_assertion, validate_evidence
from juya.temporal import before_cutoff, cutoff, time_bound

PROJECTION_VERSION = "m2-query-1"


def safe_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        u = urlsplit(value)
        if u.scheme == "https" and u.hostname and not u.username and not u.password:
            return value
    except ValueError:
        pass
    return None


@dataclass(frozen=True)
class Context:
    valid_at: str
    knowledge_mode: str = "as_known"
    recorded_at: str | None = None
    observed_now: str = ""

    def __post_init__(self) -> None:
        if self.knowledge_mode not in {"as_known", "retrospective"}:
            raise ValueError("Invalid knowledge mode")
        cutoff(self.valid_at)
        if self.recorded_at:
            cutoff(self.recorded_at)
        if not self.observed_now:
            object.__setattr__(self, "observed_now", now())

    @property
    def knowledge(self) -> str:
        return self.valid_at if self.knowledge_mode == "as_known" else self.observed_now

    def recorded(self, value: str) -> bool:
        limit = self.recorded_at or self.observed_now
        return before_cutoff(cutoff(value), cutoff(limit), exclusive=len(limit) == 10)

    def permits(self, value: dict[str, Any], *, knowledge: bool = False) -> bool:
        bound = time_bound(value)
        limit = self.knowledge if knowledge else self.valid_at
        return bound is not None and before_cutoff(
            bound,
            cutoff(limit),
            exclusive=len(limit) == 10,
            date_bound=len(value.get("upper", value.get("value", ""))) == 10,
        )

    def active(self, a: dict[str, Any]) -> bool:
        end = time_bound(a["valid_until"]) if a.get("valid_until") else None
        return self.permits(a["valid_from"]) and not (end and cutoff(self.valid_at) >= end)

    def metadata(self) -> dict[str, Any]:
        return {
            "valid_at": self.valid_at,
            "valid_cutoff": cutoff(self.valid_at).isoformat(),
            "knowledge_mode": self.knowledge_mode,
            "knowledge_cutoff": cutoff(self.knowledge).isoformat(),
            "recorded_cutoff": cutoff(self.recorded_at or self.observed_now).isoformat(),
            "precision": "day" if len(self.valid_at) == 10 else "instant",
            "day_boundary": "Asia/Shanghai exclusive next midnight",
            "projection_version": PROJECTION_VERSION,
            "empty_reason": "Insufficient eligible evidence does not prove absence of a model or capability",
        }


def dataset_revision(c: sqlite3.Connection) -> str:
    h = hashlib.sha256()
    for table in (
        "event_revisions",
        "entities",
        "relation_revisions",
        "review_decisions",
        "model_serving_revisions",
        "identity_decisions",
        "conflict_observations",
    ):
        exists = c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone()
        if exists:
            for row in c.execute(f"SELECT * FROM {table} ORDER BY id"):
                h.update(json.dumps(tuple(row), ensure_ascii=False).encode())
    return h.hexdigest()


def catalog_event(c: sqlite3.Connection, revision: sqlite3.Row) -> dict[str, Any]:
    data = json.loads(revision["data_json"])
    return {
        "id": revision["event_id"],
        "revision_id": revision["id"],
        "recorded_at": revision["recorded_at"],
        "entity_ids": [
            r[0]
            for r in c.execute(
                "SELECT entity_id FROM event_subjects WHERE revision_id=? ORDER BY entity_id",
                (revision["id"],),
            )
        ],
        "statuses": sorted({a["status"] for a in data["assertions"]}),
        **data,
    }


def project(root: Path, c: sqlite3.Connection, ctx: Context) -> list[dict[str, Any]]:
    """Select versions before effective-time filtering; validate only referenced evidence."""
    selected: dict[str, tuple[sqlite3.Row, dict[str, Any]]] = {}
    for r in c.execute(
        "SELECT ar.*,a.event_id,er.revision,er.recorded_at,er.data_json AS event_json "
        "FROM assertion_revisions ar JOIN assertions a ON a.id=ar.assertion_id "
        "JOIN event_revisions er ON er.id=ar.revision_id ORDER BY er.revision,ar.id"
    ):
        a = json.loads(r["data_json"])
        if ctx.recorded(r["recorded_at"]) and ctx.permits(a["known_from"], knowledge=True):
            selected[r["assertion_id"]] = (r, a)
    events: dict[str, dict[str, Any]] = {}
    checked: set[str] = set()
    for r, a in selected.values():
        if not ctx.active(a):
            continue
        for eid in a["evidence_ids"]:
            if eid not in checked:
                ev = c.execute("SELECT data_json FROM evidence WHERE id=?", (eid,)).fetchone()
                validate_evidence(root, c, json.loads(ev[0]))
                checked.add(eid)
        if a["status"] == "verified":
            validate_assertion(c, a)
        e = json.loads(r["event_json"])
        metadata_eligible = before_cutoff(
            cutoff(r["recorded_at"]), cutoff(ctx.knowledge), exclusive=len(ctx.knowledge) == 10
        ) and all(
            ctx.permits(item["known_from"], knowledge=True) and ctx.active(item) for item in e["assertions"]
        )
        event = events.setdefault(
            r["event_id"],
            {
                "id": r["event_id"],
                "title": "",
                "type": "",
                "revision": 0,
                "assertions": [],
                "entity_ids": [],
            },
        )
        if r["revision"] > event["revision"]:
            event.update(
                title=e["title"] if metadata_eligible else f"{a['predicate']}: {a['value']}",
                type=e["type"] if metadata_eligible else a["predicate"],
                revision=r["revision"],
                revision_id=r["revision_id"],
                recorded_at=r["recorded_at"],
            )
            event["entity_ids"] = [
                x[0]
                for x in c.execute(
                    "SELECT entity_id FROM event_subjects WHERE revision_id=? ORDER BY entity_id",
                    (r["revision_id"],),
                )
            ]
            if not metadata_eligible:
                event["entity_ids"] = [r["subject_id"]]
        event["assertions"].append(
            {
                **a,
                "id": r["assertion_id"],
                "subject_id": r["subject_id"],
                "revision_id": r["id"],
                "recorded_at": r["recorded_at"],
            }
        )
    for e in events.values():
        e["statuses"] = sorted({a["status"] for a in e["assertions"]})
        e["conservative_knowledge_upper_bound"] = any(
            a["known_from"]["precision"] == "upper_bound" for a in e["assertions"]
        )
    return sorted(events.values(), key=lambda e: e["id"])


def evidence_view(root: Path, c: sqlite3.Connection, eid: str) -> dict[str, Any]:
    r = c.execute("SELECT * FROM evidence WHERE id=?", (eid,)).fetchone()
    if r is None:
        raise LookupError("Evidence not found")
    d = json.loads(r["data_json"])
    validate_evidence(root, c, d)
    doc = c.execute(
        "SELECT id,url,observed_at,sha256,media_type FROM evidence_documents WHERE id=?", (r["document_id"],)
    ).fetchone()
    news = c.execute(
        "SELECT title FROM news_revisions WHERE item_id=? AND result_id=?", (r["news_id"], r["parse_id"])
    ).fetchone()
    origin = c.execute("SELECT url FROM versions WHERE id=?", (r["version_id"],)).fetchone()
    news_excerpt = raw_path(root, r["artifact_sha"]).read_bytes()[r["start_byte"] : r["end_byte"]].decode()
    return {
        "id": eid,
        "news_id": r["news_id"],
        "news_title": news[0],
        "news_url": safe_url(origin[0]),
        "news_excerpt": news_excerpt[:400],
        "artifact_sha": r["artifact_sha"],
        "version_id": r["version_id"],
        "parse_id": r["parse_id"],
        "start_byte": r["start_byte"],
        "end_byte": r["end_byte"],
        "excerpt_hash": r["excerpt_hash"],
        "source_url": safe_url(r["source_url"]),
        "quote": d.get("quote", "")[:600],
        "qualification": d.get("qualification"),
        "reviewer": d.get("reviewer"),
        "reason": d.get("reason"),
        "supports": d.get("supports"),
        "document_start": d.get("document_start"),
        "document_end": d.get("document_end"),
        "official_document": ({**dict(doc), "url": safe_url(doc["url"])} if doc else None),
        "news_role": "Juya report, not independent confirmation",
        "view": "audit_evidence",
    }


def connection(root: Path) -> sqlite3.Connection:
    c = read_db(root)
    c.execute("PRAGMA query_only=ON")
    c.execute("BEGIN")
    return c
