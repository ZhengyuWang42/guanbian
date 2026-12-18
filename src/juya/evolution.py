"""Explicit reviewed event ledger. No extraction, network calls, or inferred identity."""

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from juya.archive import locked, now, raw_path, read_db, sha256
from juya.backup import backup, default_destination
from juya.parsing import encode
from juya.remote_content import restore_excerpt
from juya.temporal import before_cutoff, cutoff, time_bound

ENTITY_TYPES = {"Organization", "ModelFamily", "Model", "Product"}
EVENT_TYPES = {
    "model_released",
    "model_updated",
    "product_launched",
    "feature_added",
    "capability_announced",
    "api_changed",
    "availability_changed",
    # Availability means access/rollout/withdrawal; a name-only change is separate.
    "product_renamed",
    # Billing changes do not imply a changed API interface or functionality.
    "price_changed",
}
STATUSES = {"candidate", "reported", "verified", "disputed", "retracted"}
DDL = [
    (
        "CREATE TABLE entities(id TEXT PRIMARY KEY, seed_key TEXT UNIQUE NOT NULL, kind TEXT NOT "
        "NULL, data_json TEXT NOT NULL, recorded_at TEXT NOT NULL) "
    ),
    (
        "CREATE TABLE entity_aliases(entity_id TEXT NOT NULL REFERENCES entities(id), name TEXT NOT "
        "NULL, basis TEXT NOT NULL, PRIMARY KEY(entity_id,name)) "
    ),
    (
        "CREATE TABLE evolution_events(id TEXT PRIMARY KEY, seed_key TEXT UNIQUE NOT NULL, "
        "recorded_at TEXT NOT NULL) "
    ),
    (
        "CREATE TABLE event_revisions(id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES "
        "evolution_events(id), revision INTEGER NOT NULL, previous_id TEXT REFERENCES "
        "event_revisions(id), payload_hash TEXT NOT NULL, data_json TEXT NOT NULL, recorded_at TEXT "
        "NOT NULL, UNIQUE(event_id,revision)) "
    ),
    (
        "CREATE TABLE event_subjects(revision_id TEXT NOT NULL REFERENCES event_revisions(id), "
        "entity_id TEXT NOT NULL REFERENCES entities(id), role TEXT NOT NULL, PRIMARY "
        "KEY(revision_id,entity_id,role)) "
    ),
    (
        "CREATE TABLE assertions(id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES "
        "evolution_events(id), seed_key TEXT NOT NULL, UNIQUE(event_id,seed_key)) "
    ),
    (
        "CREATE TABLE assertion_revisions(id TEXT PRIMARY KEY, assertion_id TEXT NOT NULL "
        "REFERENCES assertions(id), revision_id TEXT NOT NULL REFERENCES event_revisions(id), "
        "subject_id TEXT NOT NULL REFERENCES entities(id), status TEXT NOT NULL, data_json TEXT NOT "
        "NULL, UNIQUE(assertion_id,revision_id)) "
    ),
    (
        "CREATE TABLE evidence_documents(id TEXT PRIMARY KEY, url TEXT NOT NULL, observed_at TEXT "
        "NOT NULL, body BLOB NOT NULL, sha256 TEXT NOT NULL, media_type TEXT NOT NULL, "
        "UNIQUE(url,sha256,observed_at)) "
    ),
    (
        "CREATE TABLE evidence(id TEXT PRIMARY KEY, news_id TEXT NOT NULL REFERENCES "
        "news_items(id), parse_id TEXT NOT NULL REFERENCES parsed_issues(id), artifact_sha TEXT NOT "
        "NULL REFERENCES artifacts(sha256), version_id INTEGER NOT NULL REFERENCES versions(id), "
        "start_byte INTEGER NOT NULL, end_byte INTEGER NOT NULL, excerpt_hash TEXT NOT NULL, "
        "source_url TEXT, document_id TEXT REFERENCES evidence_documents(id), data_json TEXT NOT "
        "NULL) "
    ),
    (
        "CREATE TABLE assertion_evidence(assertion_revision_id TEXT NOT NULL REFERENCES "
        "assertion_revisions(id), evidence_id TEXT NOT NULL REFERENCES evidence(id), PRIMARY "
        "KEY(assertion_revision_id,evidence_id)) "
    ),
]


def identity(kind: str, key: str) -> str:
    if not key or len(key) > 200:
        raise ValueError("Invalid explicit identity key")
    return uuid.uuid5(uuid.NAMESPACE_URL, f"juya-evolution:{kind}:{key}").hex


def migrate_events(root: Path) -> dict[str, Any]:
    c = read_db(root)
    version = c.execute("PRAGMA user_version").fetchone()[0]
    c.close()
    if version in (4, 5, 6):
        return {"ok": True, "status": "already_current", "schema_version": version}
    if version != 3:
        raise ValueError("M1-A requires schema v3; migrate earlier stages explicitly")
    destination = default_destination()
    backup(root, destination)
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] != 3:
                raise ValueError("Schema changed during backup")
            for sql in DDL:
                c.execute(sql)
            c.execute("PRAGMA user_version=4")
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    return {"ok": True, "schema_version": 4, "backup": str(destination)}


def immutable(c: sqlite3.Connection, table: str, values: dict[str, Any]) -> bool:
    old = c.execute(f"SELECT * FROM {table} WHERE id=?", (values["id"],)).fetchone()
    if old:
        if any(old[k] != v for k, v in values.items() if k != "recorded_at"):
            raise ValueError(f"Immutable identity changed: {table}/{values['id']}")
        return False
    c.execute(
        f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
        tuple(values.values()),
    )
    return True


def import_events(
    root: Path, seed: dict[str, Any], *, execute: bool = False, document_root: Path = Path(".")
) -> dict[str, Any]:
    """One atomic bundle; preview validates and rolls back. Recorded time is never supplied by seeds."""
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            schema_version = c.execute("PRAGMA user_version").fetchone()[0]
            if schema_version not in (4, 5, 6):
                raise ValueError("Run migrate-events first")
            c.execute("BEGIN IMMEDIATE")
            recorded = now()
            if seed.get("format") != "juya-events-v1":
                raise ValueError("Unknown seed format")
            if seed.get("candidates"):
                if schema_version < 5:
                    raise ValueError("Candidate bundle requires schema v5")
                from juya.review import import_candidates

                import_candidates(root, c, seed["candidates"], recorded)
            for e in seed["entities"]:
                if {"id", "recorded_at"} & e.keys():
                    raise ValueError("Entity IDs and recorded time are system-owned")
                if e["kind"] not in ENTITY_TYPES or not e.get("identity_basis"):
                    raise ValueError("Entity type/identity basis required")
                eid = identity("entity", e["key"])
                immutable(
                    c,
                    "entities",
                    dict(
                        id=eid, seed_key=e["key"], kind=e["kind"], data_json=encode(e), recorded_at=recorded
                    ),
                )
                for alias in e.get("aliases", []):
                    if not alias.get("basis"):
                        raise ValueError("Alias requires source or explicit review basis")
                    c.execute(
                        "INSERT OR IGNORE INTO entity_aliases VALUES (?,?,?)",
                        (eid, alias["name"], alias["basis"]),
                    )
            for doc in seed.get("documents", []):
                stored_doc = c.execute(
                    "SELECT body FROM evidence_documents WHERE id=?", (doc["id"],)
                ).fetchone()
                if stored_doc is not None:
                    body = stored_doc[0]
                else:
                    path = (document_root / doc["path"]).resolve()
                    if not path.is_relative_to(document_root.resolve()):
                        raise ValueError("Document path escapes approved directory")
                    body = path.read_bytes()
                if len(body) > 5 * 1024 * 1024 or sha256(body) != doc["sha256"]:
                    raise ValueError("Document size/hash mismatch")
                if cutoff(doc["observed_at"]) > cutoff(recorded):
                    raise ValueError("Future observation")
                immutable(
                    c,
                    "evidence_documents",
                    dict(
                        id=doc["id"],
                        url=doc["url"],
                        observed_at=doc["observed_at"],
                        body=body,
                        sha256=doc["sha256"],
                        media_type=doc["media_type"],
                    ),
                )
            for ev in seed["evidence"]:
                ev = restore_excerpt(
                    c,
                    ev,
                    ev.get("document_id", ""),
                    {"quote": ("document_start", "document_end"), "date_quote": ("date_start", "date_end")},
                )
                validate_evidence(root, c, ev)
                row = c.execute(
                    "SELECT v.* FROM news_items n JOIN versions v ON v.id=n.version_id WHERE n.id=?",
                    (ev["news_id"],),
                ).fetchone()
                immutable(
                    c,
                    "evidence",
                    dict(
                        id=ev["id"],
                        news_id=ev["news_id"],
                        parse_id=ev["parse_id"],
                        artifact_sha=row["sha256"],
                        version_id=row["id"],
                        start_byte=ev["start_byte"],
                        end_byte=ev["end_byte"],
                        excerpt_hash=ev["excerpt_hash"],
                        source_url=ev.get("source_url"),
                        document_id=ev.get("document_id"),
                        data_json=encode(ev),
                    ),
                )
            if schema_version >= 5:
                from juya.review import apply_reviews

                apply_reviews(c, seed, recorded)
            added = 0
            for event in seed["events"]:
                if {"id", "event_id", "recorded_at"} & event.keys():
                    raise ValueError("Event IDs and recorded time are system-owned")
                if type(event["revision"]) is not int or event["revision"] < 1:
                    raise ValueError("Revision must be a positive integer")
                if event["type"] not in EVENT_TYPES or not event.get("identity_basis"):
                    raise ValueError("Event type and explicit matching basis required")
                if not event.get("reviewer") or not event.get("reason"):
                    raise ValueError("Revision needs reviewer and reason")
                eid = identity("event", event["key"])
                immutable(c, "evolution_events", dict(id=eid, seed_key=event["key"], recorded_at=recorded))
                revision = event["revision"]
                rid = identity("event-revision", f"{eid}:{revision}")
                old = c.execute("SELECT * FROM event_revisions WHERE id=?", (rid,)).fetchone()
                payload = encode(event)
                if old:
                    if old["data_json"] != payload:
                        raise ValueError("Changed revision must append a new revision")
                    continue
                reviewed = []
                if schema_version >= 5:
                    from juya.review import guard_event

                    reviewed = guard_event(c, event)
                previous = c.execute(
                    "SELECT * FROM event_revisions WHERE event_id=? ORDER BY revision DESC LIMIT 1", (eid,)
                ).fetchone()
                if revision != (previous["revision"] + 1 if previous else 1):
                    raise ValueError("Revision must append sequentially")
                if previous:
                    old_keys = {a["key"] for a in json.loads(previous["data_json"])["assertions"]}
                    if not old_keys.issubset({a["key"] for a in event["assertions"]}):
                        raise ValueError("Omitted assertions must be explicitly retracted")
                    old_assertions = {a["key"]: a for a in json.loads(previous["data_json"])["assertions"]}
                    for assertion in event["assertions"]:
                        prior = old_assertions.get(assertion["key"])
                        if prior and any(prior[k] != assertion[k] for k in ("subject", "predicate")):
                            raise ValueError("Changed subject/predicate requires separate assertion identity")
                immutable(
                    c,
                    "event_revisions",
                    dict(
                        id=rid,
                        event_id=eid,
                        revision=revision,
                        previous_id=previous["id"] if previous else None,
                        payload_hash=sha256(payload.encode()),
                        data_json=payload,
                        recorded_at=recorded,
                    ),
                )
                for subject in event["subjects"]:
                    c.execute(
                        "INSERT INTO event_subjects VALUES (?,?,?)",
                        (rid, identity("entity", subject["entity"]), subject["role"]),
                    )
                for review in reviewed:
                    c.execute(
                        "INSERT INTO candidate_event_links VALUES (?,?,?)",
                        (review["candidate_id"], rid, review["id"]),
                    )
                if not event["assertions"]:
                    raise ValueError("Event needs atomic assertions")
                for a in event["assertions"]:
                    validate_assertion(c, a)
                    aid = identity("assertion", f"{eid}:{a['key']}")
                    arid = identity("assertion-revision", f"{rid}:{a['key']}")
                    immutable(c, "assertions", dict(id=aid, event_id=eid, seed_key=a["key"]))
                    immutable(
                        c,
                        "assertion_revisions",
                        dict(
                            id=arid,
                            assertion_id=aid,
                            revision_id=rid,
                            subject_id=identity("entity", a["subject"]),
                            status=a["status"],
                            data_json=encode(a),
                        ),
                    )
                    for evidence_id in a["evidence_ids"]:
                        c.execute("INSERT INTO assertion_evidence VALUES (?,?)", (arid, evidence_id))
                added += 1
            if schema_version >= 5:
                from juya.relations import append_relations

                append_relations(c, seed.get("relations", []), recorded)
            if execute:
                c.commit()
            else:
                c.rollback()
            return {
                "ok": True,
                "execute": execute,
                "new_revisions": added,
                "unchanged_events": len(seed["events"]) - added,
            }
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()


def validate_evidence(root: Path, c: sqlite3.Connection, ev: dict[str, Any]) -> None:
    row = c.execute(
        "SELECT r.data_json,v.sha256 FROM news_revisions r JOIN parsed_issues p ON p.id=r.result_id "
        "JOIN versions v ON v.id=p.version_id WHERE r.item_id=? AND p.id=?",
        (ev["news_id"], ev["parse_id"]),
    ).fetchone()
    if row is None:
        raise ValueError("Missing exact news/parser revision")
    news = json.loads(row["data_json"])
    raw = raw_path(root, row["sha256"]).read_bytes()
    a, b = ev["start_byte"], ev["end_byte"]
    if (
        sha256(raw) != row["sha256"]
        or not news["span"]["start_byte"] <= a < b <= news["span"]["end_byte"]
        or sha256(raw[a:b]) != ev["excerpt_hash"]
    ):
        raise ValueError("News evidence byte/hash mismatch")
    raw[a:b].decode("utf-8")
    stored = c.execute("SELECT * FROM evidence WHERE id=?", (ev["id"],)).fetchone()
    if stored:
        for key in (
            "news_id",
            "parse_id",
            "start_byte",
            "end_byte",
            "excerpt_hash",
            "source_url",
            "document_id",
        ):
            if stored[key] != ev.get(key):
                raise ValueError("Evidence query columns mismatch")
        if stored["artifact_sha"] != row["sha256"] or stored["version_id"] != news["version_id"]:
            raise ValueError("Evidence archive identity mismatch")
    if ev.get("source_url") and ev["source_url"] not in {link["url"] for link in news["links"]}:
        raise ValueError("Source URL is not present in original news")
    if ev["qualification"] not in {"juya_report", "official_statement", "rumor"}:
        raise ValueError("Invalid evidence qualification")
    if not ev.get("reviewer") or not ev.get("reason"):
        raise ValueError("Evidence review rationale required")
    if ev.get("document_id"):
        doc = c.execute("SELECT * FROM evidence_documents WHERE id=?", (ev["document_id"],)).fetchone()
        if doc is None or doc["url"] != ev["source_url"] or sha256(doc["body"]) != doc["sha256"]:
            raise ValueError("Independent document mismatch")
        if not 0 <= ev["document_start"] < ev["document_end"] <= len(doc["body"]):
            raise ValueError("Invalid official evidence byte range")
        excerpt = doc["body"][ev["document_start"] : ev["document_end"]]
        if not excerpt or excerpt.decode("utf-8") != ev["quote"]:
            raise ValueError("Official evidence excerpt mismatch")
        if ev.get("date_quote"):
            start, end = ev["date_start"], ev["date_end"]
            if (
                not 0 <= start < end <= len(doc["body"])
                or doc["body"][start:end].decode() != ev["date_quote"]
            ):
                raise ValueError("Publication date anchor mismatch")
    elif ev["qualification"] == "official_statement":
        raise ValueError("Juya alone cannot qualify as official confirmation")


def validate_assertion(c: sqlite3.Connection, a: dict[str, Any]) -> None:
    if {"assertion_id", "revision_id", "recorded_at", "event_id"} & a.keys():
        raise ValueError("Assertion IDs and recorded time are system-owned")
    if a["status"] not in STATUSES or a["predicate"] not in EVENT_TYPES or not a.get("value"):
        raise ValueError("Invalid atomic assertion")
    if a["predicate"] == "product_renamed":
        subject = c.execute(
            "SELECT kind FROM entities WHERE id=?", (identity("entity", a["subject"]),)
        ).fetchone()
        if subject is None or subject[0] != "Product":
            raise ValueError("product_renamed requires a Product subject")
    valid, known = time_bound(a["valid_from"]), time_bound(a["known_from"])
    if a.get("valid_until"):
        end = time_bound(a["valid_until"])
        if valid and end and end <= valid:
            raise ValueError("Invalid validity interval")
    if not a.get("evidence_ids") or not a.get("reason") or not a.get("scope"):
        raise ValueError("Assertion requires evidence, scope and rationale")
    for eid in a["evidence_ids"]:
        if c.execute("SELECT id FROM evidence WHERE id=?", (eid,)).fetchone() is None:
            raise ValueError("Missing evidence")
    if a["status"] == "verified":
        if valid is None or known is None:
            raise ValueError("Verified historical state requires bounded times")
        qualified = []
        for eid in a["evidence_ids"]:
            ev = json.loads(c.execute("SELECT data_json FROM evidence WHERE id=?", (eid,)).fetchone()[0])
            if ev["qualification"] == "official_statement" and ev.get("supports") == a["key"]:
                doc = c.execute(
                    "SELECT observed_at FROM evidence_documents WHERE id=?", (ev["document_id"],)
                ).fetchone()
                # Only observed upper bounds; no unproven historical public dates.
                if a["known_from"]["precision"] == "upper_bound" and known >= cutoff(doc[0]):
                    qualified.append(eid)
        if not qualified:
            raise ValueError(
                "Verified needs directly supporting official evidence and conservative knowledge bound"
            )


def list_entities(root: Path, name: str | None = None) -> dict[str, Any]:
    c = read_db(root)
    try:
        rows = c.execute("SELECT * FROM entities ORDER BY id").fetchall()
        result = []
        for row in rows:
            d = json.loads(row["data_json"])
            if name and name.casefold() not in {
                d["name"].casefold(),
                *(a["name"].casefold() for a in d.get("aliases", [])),
            }:
                continue
            result.append({"id": row["id"], **d})
        return {"entities": result, "view": "current_identity_inventory_not_historical"}
    finally:
        c.close()


def event_detail(root: Path, event_id: str | None = None) -> dict[str, Any]:
    c = read_db(root)
    try:
        rows = c.execute(
            "SELECT * FROM event_revisions WHERE (? IS NULL OR event_id=?) ORDER BY event_id,revision",
            (event_id, event_id),
        ).fetchall()
        if event_id and not rows:
            raise ValueError("Event not found")
        return {
            "revisions": [
                {
                    "id": r["id"],
                    "event_id": r["event_id"],
                    "recorded_at": r["recorded_at"],
                    **json.loads(r["data_json"]),
                }
                for r in rows
            ],
            "view": "audit_all_revisions",
        }
    finally:
        c.close()


def event_evidence(root: Path, event_id: str) -> dict[str, Any]:
    c = read_db(root)
    try:
        rows = c.execute(
            "SELECT DISTINCT e.* FROM evidence e JOIN assertion_evidence ae ON ae.evidence_id=e.id "
            "JOIN assertion_revisions ar ON ar.id=ae.assertion_revision_id "
            "JOIN assertions a ON a.id=ar.assertion_id WHERE a.event_id=? ORDER BY e.id",
            (event_id,),
        ).fetchall()
        result = []
        for r in rows:
            d = json.loads(r["data_json"])
            validate_evidence(root, c, d)
            origin = dict(c.execute("SELECT * FROM versions WHERE id=?", (r["version_id"],)).fetchone())
            document = c.execute(
                "SELECT id,url,observed_at,sha256,media_type FROM evidence_documents WHERE id=?",
                (r["document_id"],),
            ).fetchone()
            result.append(
                {
                    **dict(r),
                    "data_json": d,
                    "news_source_version": origin,
                    "independent_document": dict(document) if document else None,
                    "raw_path": str(raw_path(root, r["artifact_sha"])),
                    "excerpt": raw_path(root, r["artifact_sha"])
                    .read_bytes()[r["start_byte"] : r["end_byte"]]
                    .decode(),
                }
            )
        return {"evidence": result, "view": "audit_not_historical"}
    finally:
        c.close()


def state_at(
    root: Path,
    entity_id: str,
    valid_at: str,
    *,
    known_at: str | None = None,
    recorded_at: str | None = None,
    mode: str = "as_known",
) -> dict[str, Any]:
    if mode not in {"as_known", "retrospective"}:
        raise ValueError("Invalid knowledge mode")
    valid = cutoff(valid_at)
    recorded = cutoff(recorded_at or now())
    known = cutoff(known_at or (valid_at if mode == "as_known" else now()))
    known_exclusive = len(known_at or (valid_at if mode == "as_known" else now())) == 10
    if mode == "as_known":
        if valid < known:
            known_exclusive = len(valid_at) == 10
        elif valid == known:
            known_exclusive = known_exclusive or len(valid_at) == 10
        known = min(known, valid)
    c = read_db(root)
    try:
        if c.execute("SELECT id FROM entities WHERE id=?", (entity_id,)).fetchone() is None:
            raise ValueError("Entity not found")
        selected: dict[str, Any] = {}
        for row in c.execute(
            "SELECT a.id AS aid,a.event_id,ar.data_json,er.recorded_at,er.revision,ar.id AS arid "
            "FROM assertion_revisions ar JOIN assertions a ON a.id=ar.assertion_id "
            "JOIN event_revisions er ON er.id=ar.revision_id WHERE ar.subject_id=? ORDER BY er.revision",
            (entity_id,),
        ):
            a = json.loads(row["data_json"])
            kb = time_bound(a["known_from"])
            if (
                before_cutoff(cutoff(row["recorded_at"]), recorded, exclusive=len(recorded_at or "") == 10)
                and kb is not None
                and before_cutoff(
                    kb,
                    known,
                    exclusive=known_exclusive,
                    date_bound=len(a["known_from"].get("upper", a["known_from"].get("value", ""))) == 10,
                )
            ):
                selected[row["aid"]] = (row, a)
        facts = []
        for row, a in selected.values():
            vb = time_bound(a["valid_from"])
            end = time_bound(a["valid_until"]) if a.get("valid_until") else None
            if (
                a["status"] != "verified"
                or vb is None
                or not before_cutoff(
                    vb,
                    valid,
                    exclusive=len(valid_at) == 10,
                    date_bound=len(a["valid_from"].get("upper", a["valid_from"].get("value", ""))) == 10,
                )
                or (end and valid >= end)
            ):
                continue
            validate_assertion(c, a)
            for eid in a["evidence_ids"]:
                validate_evidence(
                    root,
                    c,
                    json.loads(c.execute("SELECT data_json FROM evidence WHERE id=?", (eid,)).fetchone()[0]),
                )
            facts.append(
                {
                    "assertion_id": row["aid"],
                    "revision_id": row["arid"],
                    "event_id": row["event_id"],
                    "recorded_at": row["recorded_at"],
                    **a,
                }
            )
        return {
            "entity_id": entity_id,
            "mode": mode,
            "valid_cutoff": valid.isoformat(),
            "knowledge_cutoff": known.isoformat(),
            "recorded_cutoff": recorded.isoformat(),
            "facts": facts,
            "meaning": "verified historical assertions, not perpetual present availability",
        }
    finally:
        c.close()


def evolution_errors(root: Path, c: sqlite3.Connection) -> list[str]:
    errors = []
    try:
        for d in c.execute("SELECT * FROM evidence_documents"):
            if sha256(d["body"]) != d["sha256"]:
                raise ValueError("Evidence snapshot hash mismatch")
        for ev in c.execute("SELECT data_json FROM evidence"):
            validate_evidence(root, c, json.loads(ev[0]))
        for ar in c.execute("SELECT * FROM assertion_revisions"):
            a = json.loads(ar["data_json"])
            validate_assertion(c, a)
            if ar["status"] != a["status"] or ar["subject_id"] != identity("entity", a["subject"]):
                raise ValueError("Assertion query projection mismatch")
            links = {
                r[0]
                for r in c.execute(
                    "SELECT evidence_id FROM assertion_evidence WHERE assertion_revision_id=?", (ar["id"],)
                )
            }
            if links != set(a["evidence_ids"]):
                raise ValueError("Assertion evidence projection mismatch")
        for er in c.execute("SELECT * FROM event_revisions"):
            if sha256(er["data_json"].encode()) != er["payload_hash"]:
                raise ValueError("Event revision hash mismatch")
            event = json.loads(er["data_json"])
            projections = [
                json.loads(r[0])
                for r in c.execute(
                    "SELECT data_json FROM assertion_revisions WHERE revision_id=? ORDER BY id", (er["id"],)
                )
            ]
            if sorted(map(encode, projections)) != sorted(map(encode, event["assertions"])):
                raise ValueError("Event/assertion projection mismatch")
            subjects = {
                tuple(r)
                for r in c.execute(
                    "SELECT entity_id,role FROM event_subjects WHERE revision_id=?", (er["id"],)
                )
            }
            if subjects != {(identity("entity", s["entity"]), s["role"]) for s in event["subjects"]}:
                raise ValueError("Event subjects mismatch")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        errors.append(str(exc))
    return errors
