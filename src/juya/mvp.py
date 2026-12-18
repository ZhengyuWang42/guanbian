"""Append-only service and identity decisions; explicit migration and isolated rebuild."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from juya.archive import locked, now, read_db, sha256
from juya.backup import backup, default_destination
from juya.evolution import validate_evidence
from juya.parsing import encode
from juya.query import Context, connection, dataset_revision, project
from juya.relations import relations_at
from juya.remote_content import restore_excerpt
from juya.temporal import cutoff, time_bound

TABLES = {
    "serving": "model_serving_revisions",
    "identity": "identity_decisions",
    "conflict": "conflict_observations",
}
DDL = [
    f"CREATE TABLE {table}(id TEXT PRIMARY KEY, decision_key TEXT NOT NULL, revision INTEGER NOT NULL, "
    f"previous_id TEXT REFERENCES {table}(id), data_json TEXT NOT NULL, payload_hash TEXT NOT NULL, "
    "recorded_at TEXT NOT NULL, UNIQUE(decision_key,revision))"
    for table in TABLES.values()
]


def migrate_mvp(root: Path) -> dict[str, Any]:
    c = read_db(root)
    version = c.execute("PRAGMA user_version").fetchone()[0]
    c.close()
    if version == 6:
        return {"ok": True, "schema_version": 6, "status": "already_current"}
    if version != 5:
        raise ValueError("M2 requires schema v5")
    destination = default_destination()
    backup(root, destination)
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] != 5:
                raise ValueError("Schema changed during backup")
            for sql in DDL:
                c.execute(sql)
            c.execute("PRAGMA user_version=6")
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    return {"ok": True, "schema_version": 6, "backup": str(destination)}


def validate_decision(root: Path, c: sqlite3.Connection, d: dict[str, Any]) -> None:
    kind = d["kind"]
    if kind not in TABLES or not d.get("actor") or not d.get("reason") or not d.get("scope"):
        raise ValueError("Decision needs kind, actor, reason and explicit scope")
    if d.get("actor_kind") not in {"agent_review", "human"}:
        raise ValueError("No automatic semantic decision rule is registered")
    if d.get("status") not in {"verified", "reported", "disputed", "retracted"}:
        raise ValueError("Invalid decision status")
    for field in ("valid_from", "known_from"):
        bound = time_bound(d[field])
        if d["status"] == "verified" and bound is None:
            raise ValueError("Verified decision needs bounded time")
    if d.get("valid_until"):
        end = time_bound(d["valid_until"])
        start = time_bound(d["valid_from"])
        if not end or not start or end <= start:
            raise ValueError("Invalid decision interval")
    if not d.get("evidence_ids"):
        raise ValueError("Decision requires evidence")
    for eid in d["evidence_ids"]:
        r = c.execute("SELECT data_json,document_id FROM evidence WHERE id=?", (eid,)).fetchone()
        if r is None:
            raise ValueError("Missing decision evidence")
        ev = json.loads(r[0])
        validate_evidence(root, c, ev)
        if d["status"] == "verified" and (not r[1] or ev.get("qualification") != "official_statement"):
            raise ValueError("Verified decision needs official supporting evidence")
    if d["status"] == "verified":
        # Decision-specific anchoring: a model launch excerpt is not automatically hosting/identity evidence.
        support = d["support"]
        if support["evidence_id"] not in d["evidence_ids"]:
            raise ValueError("Support evidence must be explicitly referenced")
        doc = c.execute(
            "SELECT doc.* FROM evidence_documents doc JOIN evidence e ON e.document_id=doc.id WHERE e.id=?",
            (support["evidence_id"],),
        ).fetchone()
        a, b = support["start_byte"], support["end_byte"]
        if not doc or not 0 <= a < b <= len(doc["body"]) or doc["body"][a:b].decode() != support["quote"]:
            raise ValueError("Decision-specific quote mismatch")
        known = time_bound(d["known_from"])
        if d["known_from"]["precision"] != "upper_bound" or not known or known < cutoff(doc["observed_at"]):
            raise ValueError("Decision requires conservative observed knowledge bound")

    def entity(eid: str, kinds: set[str]) -> None:
        r = c.execute("SELECT kind FROM entities WHERE id=?", (eid,)).fetchone()
        if not r or r[0] not in kinds:
            raise ValueError("Invalid entity type or identity")

    if kind == "serving":
        entity(d["model_id"], {"Model"})
        entity(d["provider_id"], {"Organization"})
        if not d.get("channel") or not d.get("api_identifier") or not d.get("support_basis"):
            raise ValueError("Serving requires channel, API identifier and explicit hosting support")
    elif kind == "identity":
        if d.get("action") not in {"alias", "merge", "split", "distinct"}:
            raise ValueError("Unsupported identity action")
        ids = d["entity_ids"]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("Distinct entity IDs required")
        for eid in ids:
            entity(eid, {"Organization", "ModelFamily", "Model", "Product"})
        if d["action"] == "alias" and not d.get("name"):
            raise ValueError("Alias requires a name")
        if d["action"] != "alias" and len(ids) < 2:
            raise ValueError("Identity decision requires two entities")
        if d["action"] in {"merge", "split"}:
            if d.get("actor_kind") != "human":
                raise ValueError("Merge/split requires explicit human decision")
            kinds = {c.execute("SELECT kind FROM entities WHERE id=?", (eid,)).fetchone()[0] for eid in ids}
            if len(kinds) != 1:
                raise ValueError("Cannot merge model, family, product or organization types")
            if d["action"] == "merge" and d.get("canonical_id") not in ids:
                raise ValueError("Merge requires an explicit preserved canonical ID")
    else:
        refs = d.get("assertion_revision_ids", [])
        relation_refs = d.get("relation_revision_ids", [])
        if len(set(refs)) + len(set(relation_refs)) < 2 or not d.get("incompatibility_basis"):
            raise ValueError("Conflict requires both versions and incompatibility explanation")
        required_evidence: set[str] = set()
        for rid in refs:
            row = c.execute("SELECT data_json FROM assertion_revisions WHERE id=?", (rid,)).fetchone()
            if not row:
                raise ValueError("Missing conflict assertion")
            required_evidence.update(json.loads(row[0])["evidence_ids"])
        for rid in relation_refs:
            row = c.execute("SELECT evidence_id FROM relation_revisions WHERE id=?", (rid,)).fetchone()
            if not row:
                raise ValueError("Missing conflict relation")
            required_evidence.add(row[0])
        if not required_evidence.issubset(d["evidence_ids"]):
            raise ValueError("Conflict must retain evidence from both sides")


def append_decisions(root: Path, bundle: dict[str, Any], *, execute: bool = False) -> dict[str, Any]:
    with locked(root):
        c = sqlite3.connect(root / "atlas.sqlite3")
        c.row_factory = sqlite3.Row
        added = 0
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] != 6:
                raise ValueError("Explicit M2 migration required")
            recorded = now()
            for d in bundle["decisions"]:
                support = d.get("support", {})
                if "controlled_excerpt" in support:
                    ev = c.execute(
                        "SELECT document_id FROM evidence WHERE id=?", (support["evidence_id"],)
                    ).fetchone()
                    d = {
                        **d,
                        "support": restore_excerpt(
                            c, support, ev[0] if ev else "", {"quote": ("start_byte", "end_byte")}
                        ),
                    }
                validate_decision(root, c, d)
                table = TABLES[d["kind"]]
                payload = encode(d)
                old = c.execute(f"SELECT * FROM {table} WHERE id=?", (d["id"],)).fetchone()
                if old:
                    if old["data_json"] != payload:
                        raise ValueError("Immutable decision changed")
                    continue
                latest = c.execute(
                    f"SELECT * FROM {table} WHERE decision_key=? ORDER BY revision DESC LIMIT 1", (d["key"],)
                ).fetchone()
                if d["revision"] != (latest["revision"] + 1 if latest else 1):
                    raise ValueError("Decision revision must be consecutive")
                if d.get("previous_id") != (latest["id"] if latest else None):
                    raise ValueError("Decision must reference previous revision")
                if d["kind"] == "identity" and (latest or d["action"] in {"merge", "split"}):
                    bound = time_bound(d["known_from"])
                    if bound is None or bound < cutoff(recorded):
                        raise ValueError(
                            "Identity correction/merge knowledge cannot predate its audit decision"
                        )
                if latest:
                    prior = json.loads(latest["data_json"])
                    keys = (
                        ("model_id", "provider_id", "channel", "api_identifier")
                        if d["kind"] == "serving"
                        else ()
                    )
                    if any(prior[k] != d[k] for k in keys):
                        raise ValueError("Serving identity cannot change")
                c.execute(
                    f"INSERT INTO {table} VALUES(?,?,?,?,?,?,?)",
                    (
                        d["id"],
                        d["key"],
                        d["revision"],
                        d.get("previous_id"),
                        payload,
                        sha256(payload.encode()),
                        recorded,
                    ),
                )
                added += 1
            if execute:
                c.commit()
            else:
                c.rollback()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
        return {"execute": execute, "new_decisions": added}


def decisions_at(c: sqlite3.Connection, kind: str, ctx: Context) -> list[dict[str, Any]]:
    table = TABLES[kind]
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
        return []
    selected = {}
    for r in c.execute(f"SELECT * FROM {table} ORDER BY revision,id"):
        d = json.loads(r["data_json"])
        if ctx.recorded(r["recorded_at"]) and ctx.permits(d["known_from"], knowledge=True):
            selected[r["decision_key"]] = {**d, "recorded_at": r["recorded_at"]}
    return [d for d in selected.values() if ctx.active(d) and d["status"] != "retracted"]


def resolve_identity(c: sqlite3.Connection, name: str, ctx: Context) -> dict[str, Any]:
    # Unversioned inventory aliases are deliberately excluded from historical resolution.
    decisions = [
        d
        for d in decisions_at(c, "identity", ctx)
        if d.get("name", "").casefold() == name.casefold()
        and d["status"] == "verified"
        and d["action"] == "alias"
    ]
    original_ids = sorted({eid for d in decisions for eid in d["entity_ids"]})
    redirects: dict[str, set[str]] = {}
    for d in decisions_at(c, "identity", ctx):
        if d["status"] == "verified" and d["action"] == "merge":
            for eid in d["entity_ids"]:
                redirects.setdefault(eid, set()).add(d["canonical_id"])
    # Multiple incompatible active decisions remain ambiguous. No destructive rewrite or transitive guess.
    ids = sorted({target for eid in original_ids for target in redirects.get(eid, {eid})})
    return {
        "candidate_ids": ids,
        "original_ids": original_ids,
        "resolution": "confirmed" if len(ids) == 1 else "ambiguous" if ids else "unknown",
        "decisions": decisions,
        "meaning": "No implicit redirect or inferred ownership",
    }


def mvp_errors(root: Path, c: sqlite3.Connection) -> list[str]:
    errors = []
    for table in TABLES.values():
        chains: dict[str, sqlite3.Row] = {}
        for r in c.execute(f"SELECT * FROM {table} ORDER BY decision_key,revision"):
            try:
                d = json.loads(r["data_json"])
                validate_decision(root, c, d)
                previous = chains.get(r["decision_key"])
                if (
                    sha256(r["data_json"].encode()) != r["payload_hash"]
                    or r["revision"] != (previous["revision"] + 1 if previous else 1)
                    or r["previous_id"] != (previous["id"] if previous else None)
                    or d["id"] != r["id"]
                    or d["key"] != r["decision_key"]
                    or d["revision"] != r["revision"]
                    or d.get("previous_id") != r["previous_id"]
                    or TABLES[d["kind"]] != table
                ):
                    raise ValueError("Decision hash/chain mismatch")
                chains[r["decision_key"]] = r
            except (ValueError, KeyError, TypeError) as exc:
                errors.append(f"M2 decision {r['id']}: {exc}")
    return errors


def rebuild(root: Path, target: Path, ctx: Context) -> dict[str, Any]:
    """Export a deterministic checked projection; never replaces a successful generation."""
    c = connection(root)
    try:
        errors = mvp_errors(root, c) if c.execute("PRAGMA user_version").fetchone()[0] >= 6 else []
        if errors:
            raise ValueError("Invalid decision ledger")
        relations = {}
        for row in c.execute("SELECT id FROM entities ORDER BY id"):
            for relation in relations_at(
                root,
                row[0],
                ctx.valid_at,
                mode=ctx.knowledge_mode,
                known_at=ctx.knowledge,
                recorded_at=ctx.recorded_at or ctx.observed_now,
                _connection=c,
            )["relations"]:
                relations[relation["id"]] = relation
        payload = {
            "dataset_revision": dataset_revision(c),
            "context": ctx.metadata(),
            "events": project(root, c, ctx),
            "decisions": {kind: decisions_at(c, kind, ctx) for kind in TABLES},
            "relations": [relations[k] for k in sorted(relations)],
        }
        content = encode(payload).encode()
        digest = sha256(content)
        if target.exists():
            if target.read_bytes() != content:
                raise ValueError("Existing generation differs; choose a new target")
            return {"sha256": digest, "status": "unchanged"}
        # Exclusive creation only after all validation. Failure never switches active serving state.
        with target.open("xb") as f:
            f.write(content)
        return {"sha256": digest, "status": "created"}
    finally:
        c.close()
