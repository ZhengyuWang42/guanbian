"""M1-B candidate queue and append-only editorial decisions; no automatic facts."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from juya.archive import locked, now, read_db, sha256
from juya.backup import backup, default_destination
from juya.evolution import EVENT_TYPES, identity, immutable, validate_evidence
from juya.parsing import encode

RULE_VERSION = "title-change-v1"
ORGANIZATIONS = {
    "openai": ("OpenAI", "ChatGPT", "GPT-", "Codex"),
    "anthropic": ("Anthropic", "Claude"),
    "google": ("Google", "谷歌", "Gemini"),
    "deepseek": ("DeepSeek", "深度求索"),
    "alibaba": ("Alibaba", "阿里", "Qwen", "千问", "通义"),
    "zhipu": ("智谱", "GLM", "Z.ai"),
    "moonshot": ("Moonshot", "月之暗面", "Kimi"),
}
TRIGGERS = {
    "model_released": ("发布", "开源", "推出", "预览"),
    "feature_added": ("新增", "支持", "功能"),
    "api_changed": ("API", "接口"),
    "availability_changed": ("上线", "开放", "停用", "停止", "下线"),
    "model_updated": ("更新", "升级"),
    "product_launched": ("客户端", "应用"),
}
DECISIONS = {"needs_evidence", "reviewed", "accepted", "rejected", "retracted"}
DDL = [
    "CREATE TABLE event_candidates(id TEXT PRIMARY KEY, news_id TEXT NOT NULL REFERENCES news_items(id), "
    "parse_id TEXT NOT NULL REFERENCES parsed_issues(id), organization_key TEXT NOT NULL, "
    "rule_version TEXT NOT NULL, data_json TEXT NOT NULL, discovered_at TEXT NOT NULL, "
    "UNIQUE(news_id,parse_id,organization_key,rule_version))",
    "CREATE TABLE review_decisions(id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES "
    "event_candidates(id), sequence INTEGER NOT NULL, previous_id TEXT REFERENCES review_decisions(id), "
    "decision TEXT NOT NULL, actor_kind TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, "
    "event_key TEXT, event_payload_hash TEXT, data_json TEXT NOT NULL, recorded_at TEXT NOT NULL, "
    "UNIQUE(candidate_id,sequence))",
    "CREATE TABLE source_assessments(id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES "
    "event_candidates(id), document_id TEXT REFERENCES evidence_documents(id), "
    "data_json TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE candidate_event_links(candidate_id TEXT NOT NULL REFERENCES event_candidates(id), "
    "revision_id TEXT NOT NULL REFERENCES event_revisions(id), review_id TEXT NOT NULL REFERENCES "
    "review_decisions(id), PRIMARY KEY(candidate_id,revision_id))",
    "CREATE TABLE entity_relations(id TEXT PRIMARY KEY, seed_key TEXT UNIQUE NOT NULL, "
    "subject_id TEXT NOT NULL REFERENCES entities(id), predicate TEXT NOT NULL, "
    "object_id TEXT NOT NULL REFERENCES entities(id))",
    "CREATE TABLE relation_revisions(id TEXT PRIMARY KEY, relation_id TEXT NOT NULL REFERENCES "
    "entity_relations(id), revision INTEGER NOT NULL, previous_id TEXT REFERENCES relation_revisions(id), "
    "review_id TEXT NOT NULL REFERENCES review_decisions(id), evidence_id TEXT NOT NULL REFERENCES "
    "evidence(id), data_json TEXT NOT NULL, recorded_at TEXT NOT NULL, UNIQUE(relation_id,revision))",
]


def migrate_review(root: Path) -> dict[str, Any]:
    c = read_db(root)
    version = c.execute("PRAGMA user_version").fetchone()[0]
    c.close()
    if version in (5, 6):
        return {"ok": True, "schema_version": version, "status": "already_current"}
    if version != 4:
        raise ValueError("M1-B requires existing schema v4")
    destination = default_destination()
    backup(root, destination)
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] != 4:
                raise ValueError("Schema changed during backup")
            for sql in DDL:
                c.execute(sql)
            c.execute("PRAGMA user_version=5")
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    return {"ok": True, "schema_version": 5, "backup": str(destination)}


def discover_candidates(
    root: Path,
    *,
    organization: str | None = None,
    news_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
    section: str | None = None,
    quality: str | None = None,
    event_type: str | None = None,
    has_links: bool | None = None,
    linked: bool | None = None,
    limit: int | None = 40,
    execute: bool = False,
    parse_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    if (
        (limit is None and parse_ids is None)
        or (limit is not None and not 1 <= limit <= 100)
        or (organization and organization not in ORGANIZATIONS)
    ):
        raise ValueError("Registered organization and limit 1..100 required")
    if event_type and event_type not in EVENT_TYPES:
        raise ValueError("Unknown event type")
    from juya.discovery import iso_date

    for value in (start, end):
        if value:
            iso_date(value)
    if start and end and start > end:
        raise ValueError("Reversed date interval")
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            if c.execute("PRAGMA user_version").fetchone()[0] not in (5, 6):
                raise ValueError("Run migrate-review first")
            c.execute("BEGIN IMMEDIATE")
            result: list[dict[str, Any]] = []
            matched = {org: 0 for org in ORGANIZATIONS}
            selection = (
                ""
                if parse_ids is None
                else " WHERE r.result_id IN (" + ",".join("?" for _ in parse_ids) + ")"
            )
            for row in c.execute(
                "SELECT r.*,v.sha256 FROM news_revisions r JOIN news_items n ON n.id=r.item_id "
                "JOIN versions v ON v.id=n.version_id JOIN issues i ON i.id=n.issue_id "
                + selection
                + " ORDER BY i.issue_date,r.number,r.item_id,r.result_id",
                parse_ids or (),
            ).fetchall():
                d = json.loads(row["data_json"])
                if news_id and row["item_id"] != news_id:
                    continue
                if (start and d["issue_date"] < start) or (end and d["issue_date"] > end):
                    continue
                if (section and d["raw_section"] != section) or (quality and d["quality"] != quality):
                    continue
                urls = sorted({x["url"] for x in d["links"] if x["role"] != "asset"})
                if has_links is not None and bool(urls) != has_links:
                    continue
                links = [
                    r[0]
                    for r in c.execute(
                        "SELECT DISTINCT a.event_id FROM evidence e JOIN assertion_evidence ae "
                        "ON ae.evidence_id=e.id JOIN assertion_revisions ar "
                        "ON ar.id=ae.assertion_revision_id "
                        "JOIN assertions a ON a.id=ar.assertion_id WHERE e.news_id=?",
                        (row["item_id"],),
                    )
                ]
                if linked is not None and bool(links) != linked:
                    continue
                types = [t for t, words in TRIGGERS.items() if any(w in d["title"] for w in words)]
                if event_type and event_type not in types:
                    continue
                for org, aliases in ORGANIZATIONS.items():
                    if organization and org != organization:
                        continue
                    mentions = [s for s in aliases if s.casefold() in d["title"].casefold()]
                    if not mentions:
                        continue
                    matched[org] += 1
                    if limit is not None and len(result) >= limit:
                        continue
                    cid = identity("candidate", f"{row['item_id']}:{row['result_id']}:{org}:{RULE_VERSION}")
                    data = {
                        "news_id": row["item_id"],
                        "parse_id": row["result_id"],
                        "organization_key": org,
                        "mentions": mentions,
                        "entity_resolution": "unresolved_mentions_not_identity",
                        "candidate_entity_type": "Organization",
                        "candidate_types": types,
                        "proposed_change": d["title"],
                        "issue_date": d["issue_date"],
                        "raw_section": d["raw_section"],
                        "category": d["category"],
                        "quality": d["quality"],
                        "warnings": d["warnings"],
                        "urls": urls,
                        "span": d["span"],
                        "version_id": d["version_id"],
                        "artifact_sha": row["sha256"],
                        "rule_version": RULE_VERSION,
                    }
                    added = (
                        immutable(
                            c,
                            "event_candidates",
                            dict(
                                id=cid,
                                news_id=row["item_id"],
                                parse_id=row["result_id"],
                                organization_key=org,
                                rule_version=RULE_VERSION,
                                data_json=encode(data),
                                discovered_at=now(),
                            ),
                        )
                        if not c.execute("SELECT id FROM event_candidates WHERE id=?", (cid,)).fetchone()
                        else False
                    )
                    result.append(
                        {
                            "id": cid,
                            **data,
                            "new": added,
                            "existing_event_ids": links,
                            "link_basis": "exact_news_evidence_reference_not_same_event",
                        }
                    )
            c.commit() if execute else c.rollback()
            return {
                "execute": execute,
                "matched_news_by_organization": matched,
                "candidates": result,
                "new": sum(r["new"] for r in result),
            }
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()


def import_candidates(root: Path, c: sqlite3.Connection, specs: list[dict[str, Any]], recorded: str) -> None:
    """Derive candidates from exact local revisions inside the event transaction."""
    for spec in specs:
        org = spec["organization_key"]
        if org not in ORGANIZATIONS or spec["rule_version"] != RULE_VERSION:
            raise ValueError("Unregistered candidate rule")
        row = c.execute(
            "SELECT r.data_json,v.sha256 FROM news_revisions r JOIN news_items n ON n.id=r.item_id "
            "JOIN versions v ON v.id=n.version_id WHERE r.item_id=? AND r.result_id=?",
            (spec["news_id"], spec["parse_id"]),
        ).fetchone()
        if not row:
            raise ValueError("Missing candidate news revision")
        n = json.loads(row[0])
        mentions = [s for s in ORGANIZATIONS[org] if s.casefold() in n["title"].casefold()]
        if not mentions:
            raise ValueError("Candidate rule does not match news")
        validate_evidence(
            root,
            c,
            {
                "id": "candidate-check",
                "news_id": spec["news_id"],
                "parse_id": spec["parse_id"],
                "start_byte": n["span"]["start_byte"],
                "end_byte": n["span"]["end_byte"],
                "excerpt_hash": n["span"]["sha256"],
                "qualification": "juya_report",
                "reviewer": "candidate-integrity",
                "reason": "anchor",
            },
        )
        cid = identity("candidate", f"{spec['news_id']}:{spec['parse_id']}:{org}:{RULE_VERSION}")
        data = {
            "news_id": spec["news_id"],
            "parse_id": spec["parse_id"],
            "organization_key": org,
            "mentions": mentions,
            "entity_resolution": "unresolved_mentions_not_identity",
            "candidate_entity_type": "Organization",
            "candidate_types": [t for t, words in TRIGGERS.items() if any(w in n["title"] for w in words)],
            "proposed_change": n["title"],
            "issue_date": n["issue_date"],
            "raw_section": n["raw_section"],
            "category": n["category"],
            "quality": n["quality"],
            "warnings": n["warnings"],
            "urls": sorted({x["url"] for x in n["links"] if x["role"] != "asset"}),
            "span": n["span"],
            "version_id": n["version_id"],
            "artifact_sha": row[1],
            "rule_version": RULE_VERSION,
        }
        existing = c.execute("SELECT data_json FROM event_candidates WHERE id=?", (cid,)).fetchone()
        if existing:
            if existing[0] != encode(data):
                raise ValueError("Candidate immutable source changed")
            continue
        immutable(
            c,
            "event_candidates",
            dict(
                id=cid,
                news_id=spec["news_id"],
                parse_id=spec["parse_id"],
                organization_key=org,
                rule_version=RULE_VERSION,
                data_json=encode(data),
                discovered_at=recorded,
            ),
        )


def assessment(c: sqlite3.Connection, a: dict[str, Any], recorded: str) -> None:
    from juya.temporal import cutoff

    for key in ("original_url", "final_url", "publisher", "observed_at", "outcome", "limitations"):
        if not a.get(key):
            raise ValueError("Assessment needs HTTP/source/time limitations")
    if cutoff(a["observed_at"]) > cutoff(recorded):
        raise ValueError("Future observation")
    if a.get("document_id"):
        doc = c.execute("SELECT * FROM evidence_documents WHERE id=?", (a["document_id"],)).fetchone()
        if (
            not doc
            or doc["url"] != a["original_url"]
            or doc["sha256"] != a.get("sha256")
            or doc["observed_at"] != a["observed_at"]
            or a.get("http_status") != 200
        ):
            raise ValueError("Assessment snapshot mismatch")
    immutable(
        c,
        "source_assessments",
        dict(
            id=a["id"],
            candidate_id=a["candidate_id"],
            document_id=a.get("document_id"),
            data_json=encode(a),
            recorded_at=recorded,
        ),
    )


def decision(c: sqlite3.Connection, d: dict[str, Any], recorded: str) -> None:
    if d["decision"] not in DECISIONS or d["actor_kind"] not in {"agent_review", "human", "rule"}:
        raise ValueError("Invalid review actor or decision")
    if not d.get("actor") or not d.get("reason") or not d.get("policy_version"):
        raise ValueError("Review needs actor, reason and policy version")
    if d["actor_kind"] == "rule" and d["decision"] == "accepted":
        raise ValueError("No semantic auto-acceptance rule registered")
    if d["decision"] == "accepted" and (
        not d.get("event_key") or not d.get("event_payload_hash") or not d.get("assessment_ids")
    ):
        raise ValueError("Accepted review must bind exact event payload and assessments")
    for aid in d.get("assessment_ids", []):
        a = c.execute("SELECT candidate_id FROM source_assessments WHERE id=?", (aid,)).fetchone()
        if not a or a[0] != d["candidate_id"]:
            raise ValueError("Assessment belongs to another candidate")
    existing = c.execute("SELECT data_json FROM review_decisions WHERE id=?", (d["id"],)).fetchone()
    if existing:
        if existing[0] != encode(d):
            raise ValueError("Cannot overwrite review decision")
        return
    previous = c.execute(
        "SELECT id,sequence FROM review_decisions WHERE candidate_id=? ORDER BY sequence DESC LIMIT 1",
        (d["candidate_id"],),
    ).fetchone()
    if d.get("previous_id") != (previous[0] if previous else None):
        raise ValueError("Stale review; previous_id must match latest decision")
    immutable(
        c,
        "review_decisions",
        dict(
            id=d["id"],
            candidate_id=d["candidate_id"],
            sequence=previous[1] + 1 if previous else 1,
            previous_id=d.get("previous_id"),
            decision=d["decision"],
            actor_kind=d["actor_kind"],
            actor=d["actor"],
            reason=d["reason"],
            event_key=d.get("event_key"),
            event_payload_hash=d.get("event_payload_hash"),
            data_json=encode(d),
            recorded_at=recorded,
        ),
    )


def apply_reviews(c: sqlite3.Connection, seed: dict[str, Any], recorded: str) -> None:
    for a in seed.get("assessments", []):
        assessment(c, a, recorded)
    for d in seed.get("reviews", []):
        decision(c, d, recorded)


def guard_event(c: sqlite3.Connection, event: dict[str, Any]) -> list[sqlite3.Row]:
    rows = c.execute(
        "SELECT * FROM review_decisions WHERE event_key=? AND event_payload_hash=? "
        "AND decision='accepted' ORDER BY candidate_id,sequence DESC",
        (event["key"], sha256(encode(event).encode())),
    ).fetchall()
    qualified = []
    for row in rows:
        latest = c.execute(
            "SELECT id FROM review_decisions WHERE candidate_id=? "
            "AND (event_key=? OR event_key IS NULL) ORDER BY sequence DESC LIMIT 1",
            (row["candidate_id"], event["key"]),
        ).fetchone()
        if latest[0] != row["id"]:
            continue
        candidate = c.execute(
            "SELECT news_id FROM event_candidates WHERE id=?", (row["candidate_id"],)
        ).fetchone()
        evidence_ids = {eid for a in event["assertions"] for eid in a["evidence_ids"]}
        if not any(
            c.execute("SELECT 1 FROM evidence WHERE id=? AND news_id=?", (eid, candidate[0])).fetchone()
            for eid in evidence_ids
        ):
            raise ValueError("Review candidate not linked by event evidence")
        review = json.loads(row["data_json"])
        if not review.get("identity_comparison") or review.get("risk") not in {"low", "high"}:
            raise ValueError("Explicit event identity comparison and risk assessment required")
        if review["risk"] == "high" and row["actor_kind"] != "human":
            raise ValueError("High-risk acceptance requires explicit human review")
        assessed_docs = set()
        for assessment_id in review["assessment_ids"]:
            assessed = c.execute(
                "SELECT document_id,data_json FROM source_assessments WHERE id=?", (assessment_id,)
            ).fetchone()
            if assessed and json.loads(assessed[1])["outcome"] == "supports_scoped_claim":
                assessed_docs.add(assessed[0])
        for assertion in event["assertions"]:
            if assertion["status"] == "verified" and not any(
                c.execute("SELECT document_id FROM evidence WHERE id=?", (eid,)).fetchone()[0]
                in assessed_docs
                for eid in assertion["evidence_ids"]
            ):
                raise ValueError("Verified assertion lacks supporting assessed document")
        qualified.append(row)
    if not qualified:
        raise ValueError("New v5 event revision needs accepted exact-payload review")
    return qualified


def record_reviews(root: Path, bundle: dict[str, Any], *, execute: bool = False) -> dict[str, Any]:
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            before = c.total_changes
            apply_reviews(c, bundle, now())
            count = c.total_changes - before
            c.commit() if execute else c.rollback()
            return {"ok": True, "execute": execute, "new_records": count}
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()


def queue(root: Path, *, candidate_id: str | None = None, status: str | None = None) -> dict[str, Any]:
    c = read_db(root)
    try:
        result = []
        for row in c.execute(
            "SELECT * FROM event_candidates WHERE (? IS NULL OR id=?) ORDER BY id",
            (candidate_id, candidate_id),
        ):
            reviews = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM review_decisions WHERE candidate_id=? ORDER BY sequence", (row["id"],)
                )
            ]
            current = reviews[-1]["decision"] if reviews else "candidate"
            if status and status != current:
                continue
            result.append(
                {
                    **dict(row),
                    "data_json": json.loads(row["data_json"]),
                    "status": current,
                    "reviews": reviews,
                    "assessments": [
                        dict(r)
                        for r in c.execute(
                            "SELECT * FROM source_assessments WHERE candidate_id=?", (row["id"],)
                        )
                    ],
                }
            )
        return {"candidates": result, "view": "audit_not_historical"}
    finally:
        c.close()


def review_errors(root: Path, c: sqlite3.Connection) -> list[str]:
    try:
        for row in c.execute("SELECT * FROM event_candidates"):
            d = json.loads(row["data_json"])
            validate_evidence(
                root,
                c,
                {
                    "id": "candidate-check",
                    "news_id": row["news_id"],
                    "parse_id": row["parse_id"],
                    "start_byte": d["span"]["start_byte"],
                    "end_byte": d["span"]["end_byte"],
                    "excerpt_hash": d["span"]["sha256"],
                    "qualification": "juya_report",
                    "reviewer": "candidate-integrity",
                    "reason": "anchor",
                },
            )
        for row in c.execute("SELECT * FROM review_decisions ORDER BY candidate_id,sequence"):
            prior = c.execute(
                "SELECT id FROM review_decisions WHERE candidate_id=? AND sequence=?",
                (row["candidate_id"], row["sequence"] - 1),
            ).fetchone()
            if row["previous_id"] != (prior[0] if prior else None):
                raise ValueError("Review chain broken")
            d = json.loads(row["data_json"])
            if any(
                row[k] != d.get(k)
                for k in (
                    "decision",
                    "actor",
                    "actor_kind",
                    "reason",
                    "candidate_id",
                    "event_key",
                    "event_payload_hash",
                )
            ):
                raise ValueError("Review projection mismatch")
        from juya.relations import validate_relation

        for row in c.execute("SELECT * FROM source_assessments"):
            assessment(c, json.loads(row["data_json"]), row["recorded_at"])
        for link in c.execute("SELECT * FROM candidate_event_links"):
            review = c.execute("SELECT * FROM review_decisions WHERE id=?", (link["review_id"],)).fetchone()
            event = c.execute("SELECT * FROM event_revisions WHERE id=?", (link["revision_id"],)).fetchone()
            if (
                review["candidate_id"] != link["candidate_id"]
                or review["decision"] != "accepted"
                or review["event_payload_hash"] != event["payload_hash"]
            ):
                raise ValueError("Candidate/event review binding mismatch")
        for row in c.execute("SELECT * FROM relation_revisions"):
            d = json.loads(row["data_json"])
            validate_relation(c, d)
            prior = c.execute(
                "SELECT id FROM relation_revisions WHERE relation_id=? AND revision=?",
                (row["relation_id"], row["revision"] - 1),
            ).fetchone()
            if (
                row["previous_id"] != (prior[0] if prior else None)
                or row["review_id"] != d["review_id"]
                or row["evidence_id"] != d["evidence_id"]
                or row["revision"] != d["revision"]
            ):
                raise ValueError("Relation revision chain/projection mismatch")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return [str(exc)]
    return []
