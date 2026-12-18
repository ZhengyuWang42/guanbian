"""Evidence-scoped historical relationships, never inferred model lineage."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from juya.archive import now, read_db
from juya.evolution import identity, immutable, validate_evidence
from juya.parsing import encode
from juya.remote_content import restore_excerpt
from juya.temporal import before_cutoff, cutoff, time_bound

KINDS = {
    "publishes_family": ({"Organization"}, {"ModelFamily"}),
    "publishes_model": ({"Organization"}, {"Model"}),
    "provides_product": ({"Organization"}, {"Product"}),
    "member_of_family": ({"Model"}, {"ModelFamily"}),
    "offers_model": ({"Product"}, {"Model"}),
}


def validate_relation(c: sqlite3.Connection, r: dict[str, Any]) -> None:
    if r["predicate"] not in KINDS or r["status"] not in {"verified", "disputed", "retracted"}:
        raise ValueError("Unsupported relationship/status; no inferred lineage")
    for endpoint, allowed in zip(("subject", "object"), KINDS[r["predicate"]], strict=True):
        entity = c.execute(
            "SELECT kind FROM entities WHERE id=?", (identity("entity", r[endpoint]),)
        ).fetchone()
        if not entity or entity[0] not in allowed:
            raise ValueError("Relationship endpoint type mismatch")
    review = c.execute("SELECT * FROM review_decisions WHERE id=?", (r["review_id"],)).fetchone()
    if not review or review["decision"] != "accepted" or not r.get("reason"):
        raise ValueError("Relationship needs explicit accepted review and reason")
    if r["key"] not in json.loads(review["data_json"]).get("relation_keys", []):
        raise ValueError("Review does not authorize this relation")
    # The review binds relation content separately, not merely an arbitrary relation key.
    reviewed_hash = json.loads(review["data_json"]).get("relation_hashes", {}).get(r["key"])
    from juya.archive import sha256

    if reviewed_hash != sha256(encode({k: v for k, v in r.items() if k != "review_id"}).encode()):
        raise ValueError("Relation differs from reviewed payload")
    ev = c.execute("SELECT * FROM evidence WHERE id=?", (r["evidence_id"],)).fetchone()
    if not ev or not ev["document_id"]:
        raise ValueError("Relationship needs independent official evidence")
    if json.loads(ev["data_json"])["qualification"] != "official_statement":
        raise ValueError("Relationship evidence is not official")
    doc = c.execute("SELECT * FROM evidence_documents WHERE id=?", (ev["document_id"],)).fetchone()
    if sha256(doc["body"]) != doc["sha256"]:
        raise ValueError("Relationship document hash mismatch")
    a, b = r["document_start"], r["document_end"]
    if not 0 <= a < b <= len(doc["body"]) or doc["body"][a:b].decode() != r["quote"]:
        raise ValueError("Independent relation excerpt mismatch")
    vb, kb = time_bound(r["valid_from"]), time_bound(r["known_from"])
    if (
        vb is None
        or kb is None
        or r["known_from"]["precision"] != "upper_bound"
        or kb < cutoff(doc["observed_at"])
    ):
        raise ValueError("Relationship needs bounded valid time and conservative knowledge")
    if r.get("valid_until"):
        end = time_bound(r["valid_until"])
        if end is None or end <= vb:
            raise ValueError("Invalid relation interval")


def append_relations(c: sqlite3.Connection, relations: list[dict[str, Any]], recorded: str) -> None:
    for r in relations:
        if "controlled_excerpt" in r:
            ev = c.execute("SELECT document_id FROM evidence WHERE id=?", (r["evidence_id"],)).fetchone()
            r = restore_excerpt(c, r, ev[0] if ev else "", {"quote": ("document_start", "document_end")})
        validate_relation(c, r)
        rid = identity("relation", r["key"])
        immutable(
            c,
            "entity_relations",
            dict(
                id=rid,
                seed_key=r["key"],
                subject_id=identity("entity", r["subject"]),
                predicate=r["predicate"],
                object_id=identity("entity", r["object"]),
            ),
        )
        revision_id = identity("relation-revision", f"{rid}:{r['revision']}")
        if c.execute("SELECT id FROM relation_revisions WHERE id=?", (revision_id,)).fetchone():
            old = c.execute("SELECT data_json FROM relation_revisions WHERE id=?", (revision_id,)).fetchone()[
                0
            ]
            if old != encode(r):
                raise ValueError("Relation correction requires a new revision")
            continue
        previous = c.execute(
            "SELECT id,revision FROM relation_revisions WHERE relation_id=? ORDER BY revision DESC LIMIT 1",
            (rid,),
        ).fetchone()
        if type(r["revision"]) is not int or r["revision"] != (previous[1] + 1 if previous else 1):
            raise ValueError("Relation revisions must be sequential")
        immutable(
            c,
            "relation_revisions",
            dict(
                id=revision_id,
                relation_id=rid,
                revision=r["revision"],
                previous_id=previous[0] if previous else None,
                review_id=r["review_id"],
                evidence_id=r["evidence_id"],
                data_json=encode(r),
                recorded_at=recorded,
            ),
        )


def relations_at(
    root: Path,
    entity_id: str,
    valid_at: str,
    *,
    known_at: str | None = None,
    recorded_at: str | None = None,
    mode: str = "as_known",
    _connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    if mode not in {"as_known", "retrospective"}:
        raise ValueError("Invalid knowledge mode")
    valid, recorded = cutoff(valid_at), cutoff(recorded_at or now())
    known_text = known_at or (valid_at if mode == "as_known" else now())
    known, exclusive = cutoff(known_text), len(known_text) == 10
    if mode == "as_known" and valid <= known:
        exclusive = len(valid_at) == 10 or (valid == known and exclusive)
        known = valid
    c = _connection if _connection is not None else read_db(root)
    try:
        selected = {}
        for row in c.execute(
            "SELECT r.*,e.subject_id,e.object_id FROM relation_revisions r "
            "JOIN entity_relations e ON e.id=r.relation_id "
            "WHERE e.subject_id=? OR e.object_id=? ORDER BY r.revision",
            (entity_id, entity_id),
        ):
            d = json.loads(row["data_json"])
            kb = time_bound(d["known_from"])
            if (
                kb
                and before_cutoff(
                    cutoff(row["recorded_at"]), recorded, exclusive=len(recorded_at or "") == 10
                )
                and before_cutoff(
                    kb, known, exclusive=exclusive, date_bound=len(d["known_from"].get("value", "")) == 10
                )
            ):
                selected[row["relation_id"]] = (row, d)
        result = []
        for row, d in selected.values():
            vb = time_bound(d["valid_from"])
            end = time_bound(d["valid_until"]) if d.get("valid_until") else None
            if (
                d["status"] == "verified"
                and vb
                and before_cutoff(
                    vb,
                    valid,
                    exclusive=len(valid_at) == 10,
                    date_bound=len(d["valid_from"].get("value", "")) == 10,
                )
                and not (end and valid >= end)
            ):
                validate_relation(c, d)
                evidence = c.execute(
                    "SELECT data_json FROM evidence WHERE id=?", (d["evidence_id"],)
                ).fetchone()
                validate_evidence(root, c, json.loads(evidence[0]))
                result.append(
                    {
                        "id": row["relation_id"],
                        "revision_id": row["id"],
                        "recorded_at": row["recorded_at"],
                        **d,
                    }
                )
        return {
            "relations": result,
            "mode": mode,
            "valid_cutoff": valid.isoformat(),
            "knowledge_cutoff": known.isoformat(),
            "recorded_cutoff": recorded.isoformat(),
        }
    finally:
        if _connection is None:
            c.close()
