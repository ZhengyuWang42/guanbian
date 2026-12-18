"""Validate versioned model/product edits against immutable review and evidence records."""

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from juya.archive import sha256
from juya.content_workspace import IntegrityFailure, digest_object
from juya.parse_integrity import content_errors
from juya.query import Context, catalog_event, project
from juya.source_index import date_field, source_url
from juya.temporal import SHANGHAI, cutoff

COLLECTIONS = {"models": {"Model", "ModelServing"}, "products": {"Product", "Framework"}}
DRAFT_FORMAT = "juya-curation-draft-1"


def records(rows: Any, label: str) -> dict[str, Any]:
    if not isinstance(rows, list):
        raise ValueError(f"Expected a list for {label}")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", str(row.get("id"))
        ):
            raise ValueError(f"Invalid stable ID in {label}")
        if row["id"] in result:
            raise ValueError(f"Repeated stable ID in {label}: {row['id']}")
        result[row["id"]] = row
    return result


def texts(row: dict[str, Any], keys: tuple[str, ...]) -> bool:
    return all(isinstance(row.get(key), str) and bool(row[key].strip()) for key in keys)


def urls(row: dict[str, Any]) -> set[str]:
    values = row.get("sources")
    if not isinstance(values, list) or any(
        not isinstance(s, dict) or not texts(s, ("display_title", "url", "kind")) or not source_url(s["url"])
        for s in values
    ):
        raise ValueError(f"Invalid source links for {row['id']}")
    return {s["url"] for s in values}


def collection(seed: dict[str, Any], name: str) -> dict[str, dict[str, Any]]:
    if not isinstance(seed, dict) or not texts(seed, ("edition",)):
        raise ValueError(f"Missing edition for {name}")
    data = {k: records(seed[k], f"{name}/{k}") for k in ("tracks", "items", "relations")}
    tracks, nodes, edges = (data[key] for key in ("tracks", "items", "relations"))
    if any(not texts(track, ("label", "organization")) for track in tracks.values()):
        raise ValueError(f"Track is missing its label or organization in {name}")
    for row in nodes.values():
        if not texts(
            row, ("title", "english", "organization", "kind", "track", "action", "status", "summary")
        ):
            raise ValueError(f"Incomplete node {row['id']}")
        if (
            row["kind"] not in COLLECTIONS[name]
            or row["track"] not in tracks
            or row["organization"] != tracks[row["track"]]["organization"]
        ):
            raise ValueError(f"Invalid entity layer or track for {row['id']}")
        if row["kind"] == "ModelServing" and (nodes.get(row.get("subject_id"), {}).get("kind") != "Model"):
            raise ValueError(f"ModelServing {row['id']} requires its base Model")
        for key in ("modalities", "scenarios"):
            if not isinstance(row.get(key, []), list) or any(
                not isinstance(v, str) for v in row.get(key, [])
            ):
                raise ValueError(f"Invalid {key} for {row['id']}")
        urls(row)
        time = row.get("time")
        if time is not None:
            if (
                not isinstance(time, dict)
                or time.get("precision") not in {"day", "month", "year", "upper_bound", "unknown"}
                or not texts(time, ("role",))
            ):
                raise ValueError(f"Invalid time precision or role for {row['id']}")
            if time["precision"] == "unknown":
                if time.get("value"):
                    raise ValueError(f"Unknown time holds a date for {row['id']}")
            elif not isinstance(time.get("value"), str) or not date_field(
                "node", time["value"], time["precision"]
            ):
                raise ValueError(f"Invalid curated date for {row['id']}")
    model_subjects = [
        r.get("subject_id") for r in nodes.values() if r["kind"] == "Model" and r.get("subject_id")
    ]
    if len(model_subjects) != len(set(model_subjects)):
        raise ValueError("Multiple base models use the same curated subject ID")
    for row in edges.values():
        if (
            not texts(row, ("from", "to", "type", "basis"))
            or row["from"] == row["to"]
            or not {row["from"], row["to"]} <= nodes.keys()
            or not urls(row)
        ):
            raise ValueError(f"Invalid or unsourced relation {row['id']}")
    return data


def checked_review(
    root: Path,
    c: sqlite3.Connection,
    identifier: str,
    record_key: str,
    item: dict[str, Any],
    checked_parses: set[str],
    horizon: str,
) -> dict[str, Any]:
    row = c.execute(
        "SELECT r.*,e.parse_id,e.news_id,v.url AS archive_url FROM review_decisions r "
        "JOIN event_candidates e ON e.id=r.candidate_id JOIN parsed_issues p ON p.id=e.parse_id "
        "JOIN versions v ON v.id=p.version_id WHERE r.id=? AND NOT EXISTS (SELECT 1 FROM review_decisions n "
        "WHERE n.candidate_id=r.candidate_id AND n.sequence>r.sequence)",
        (identifier,),
    ).fetchone()
    if (
        row is None
        or row["decision"] not in {"reviewed", "accepted"}
        or row["actor_kind"] not in {"human", "agent_review"}
        or cutoff(row["recorded_at"]) > cutoff(horizon)
    ):
        raise ValueError(f"Current source and identity review required for {record_key}")
    data = json.loads(row["data_json"])
    if (
        data.get("curation_scope", {}).get(record_key) != digest_object(item)
        or not data.get("identity_comparison")
        or not data.get("curation_reason")
    ):
        raise ValueError(f"Review does not bind exact record, identity and scope for {record_key}")
    if row["parse_id"] not in checked_parses:
        if errors := content_errors(root, c, parse_ids=(row["parse_id"],)):
            raise IntegrityFailure("; ".join(errors))
        checked_parses.add(row["parse_id"])
    linked = {
        r[0]
        for r in c.execute(
            "SELECT url FROM source_links WHERE result_id=? AND item_id=? AND role!='asset'",
            (row["parse_id"], row["news_id"]),
        )
    }
    assessments = []
    allowed = {row["archive_url"]}
    for aid in data.get("assessment_ids", []):
        assessment = c.execute(
            "SELECT * FROM source_assessments WHERE id=? AND candidate_id=?", (aid, row["candidate_id"])
        ).fetchone()
        if assessment is None or cutoff(assessment["recorded_at"]) > cutoff(horizon):
            raise ValueError(f"Assessment missing or unavailable for {record_key}")
        metadata = json.loads(assessment["data_json"])
        if metadata["original_url"] not in linked | allowed:
            raise ValueError(f"Assessment source does not belong to the exact report in {record_key}")
        allowed.add(metadata["original_url"])
        if assessment["document_id"]:
            doc = c.execute(
                "SELECT url,sha256,body,observed_at FROM evidence_documents WHERE id=?",
                (assessment["document_id"],),
            ).fetchone()
            if (
                doc is None
                or doc["sha256"] != sha256(doc["body"])
                or doc["sha256"] != metadata.get("sha256")
                or doc["url"] != metadata["original_url"]
                or doc["observed_at"] != metadata["observed_at"]
            ):
                raise IntegrityFailure(f"Official snapshot version mismatch for {record_key}")
            if metadata.get("final_url"):
                allowed.add(metadata["final_url"])
        assessments.append(metadata)
    if not assessments:
        raise ValueError(f"A source assessment is required for {record_key}")
    return {
        "id": identifier,
        "actor": row["actor"],
        "recorded_at": row["recorded_at"],
        "candidate_id": row["candidate_id"],
        "decision": row["decision"],
        "scope": data["curation_reason"],
        "identity_basis": data["identity_comparison"],
        "allowed": allowed,
        "assessments": assessments,
        "parse_id": row["parse_id"],
        "news_id": row["news_id"],
    }


def verify_mapping(
    c: sqlite3.Connection,
    row: dict[str, Any],
    events: dict[str, Any],
    review: dict[str, Any] | None,
    nodes: dict[str, Any],
    horizon: str,
) -> None:
    ent = row.get("entity_id")
    if ent:
        entity = c.execute("SELECT kind FROM entities WHERE id=?", (ent,)).fetchone()
        base = nodes.get(row.get("subject_id", ""), {})
        base_mapping = (
            row["kind"] == "ModelServing"
            and entity
            and entity["kind"] == "Model"
            and base.get("entity_id") == ent
        )
        if not base_mapping and (entity is None or entity["kind"] != row["kind"]):
            raise ValueError(f"Entity mapping does not match {row['kind']} for {row['id']}")
    if not row.get("event_id"):
        return
    event = events.get(row["event_id"])
    qualification = "reported" if row["status"] == "报道线索" else "verified"
    if qualification == "reported":
        # Explicit report mappings can point to the audit ledger when public knowledge time is unknown.
        revision = next(
            (
                r
                for r in c.execute(
                    "SELECT * FROM event_revisions WHERE event_id=? ORDER BY revision DESC",
                    (row["event_id"],),
                )
                if cutoff(r["recorded_at"]) <= cutoff(horizon)
            ),
            None,
        )
        event = catalog_event(c, revision) if revision is not None else None
    if event is None or not ent or ent not in event["entity_ids"] or qualification not in event["statuses"]:
        raise ValueError(f"Event mapping or time eligibility does not match {row['id']}")
    time = row.get("time") or {}
    if time.get("precision") in {"day", "month", "year"} and not any(
        a["status"] == qualification
        and a["valid_from"]["precision"] == time["precision"]
        and a["valid_from"].get("value") == time["value"]
        for a in event["assertions"]
    ):
        raise ValueError(f"Event date or precision does not match {row['id']}")
    if (
        review
        and not c.execute(
            "SELECT 1 FROM candidate_event_links WHERE review_id=? AND revision_id=?",
            (review["id"], event["revision_id"]),
        ).fetchone()
    ):
        raise ValueError(f"Changed node {row['id']} requires review linked to its exact event revision")


def verify_scope(key: str, row: dict[str, Any], group: str, review: dict[str, Any]) -> None:
    if group == "tracks":
        return
    shown = urls(row)
    if not shown or not shown <= review["allowed"]:
        raise ValueError(f"Missing or mismatched sources for {key}")
    documented = [a for a in review["assessments"] if a.get("document_id")]
    supporting = [a for a in documented if a["outcome"] == "supports_scoped_claim"]
    if group == "relations":
        if not supporting:
            raise ValueError(f"Relation {key} requires supporting source evidence")
        return
    time = row.get("time") or {}
    precision, value = time.get("precision"), time.get("value")
    if (
        row["status"] == "报道线索"
        and not row.get("event_id")
        and precision not in {None, "unknown", "upper_bound"}
    ):
        raise ValueError(f"Report-only node cannot supply a release date for {key}")
    observation = precision == "upper_bound" and row["status"] in {"渠道观察", "名称观察"}
    if row["status"] != "报道线索" and not (
        row.get("event_id") or supporting or (observation and documented)
    ):
        raise ValueError(f"Supporting source, documented observation or qualified event required for {key}")
    if not row.get("event_id") and re.search(r"verified|已核[验实]|已确认", row["status"], re.I):
        raise ValueError(f"Ledger qualification requires a qualified event for {key}")
    if precision == "upper_bound" and not any(
        value
        in {
            a["observed_at"],
            datetime.fromisoformat(a["observed_at"]).astimezone(SHANGHAI).date().isoformat(),
        }
        for a in documented
    ):
        raise ValueError(f"Observation bound is missing or unsupported for {key}")
    if (
        precision in {"day", "month", "year"}
        and not row.get("event_id")
        and (
            "首次" in time["role"]
            or "first" in time["role"].casefold()
            or not any(value == a.get("declared_publication_date") for a in supporting)
        )
    ):
        raise ValueError(f"Document date lacks support for {key}")


def build_atlas(
    root: Path,
    c: sqlite3.Connection,
    base: dict[str, Any],
    draft: dict[str, Any],
    horizon: str,
    *,
    first: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if draft.get("format") != DRAFT_FORMAT or set(draft) - {"format", "models", "products", "reviews"}:
        raise ValueError("Expected a versioned model/product curation draft")
    requested = draft.get("reviews", {})
    if not isinstance(requested, dict):
        raise ValueError("Draft reviews must map record paths to immutable review IDs")
    atlas = {**base, **{k: draft[k] for k in COLLECTIONS if k in draft}}
    events = {}
    if any(row.get("event_id") for name in COLLECTIONS for row in atlas[name]["items"]):
        events = {
            e["id"]: e
            for e in project(
                root,
                c,
                Context(
                    datetime.fromisoformat(horizon).astimezone(SHANGHAI).date().isoformat(),
                    "retrospective",
                    observed_now=horizon,
                ),
            )
        }
    changes: dict[str, Any] = {}
    checked_parses: set[str] = set()
    for name in COLLECTIONS:
        old, new = collection(base[name], name), collection(atlas[name], name)
        if base[name] != atlas[name] and base[name]["edition"] == atlas[name]["edition"]:
            raise ValueError(f"Change the {name} edition when changing its content")
        for group, items in new.items():
            if not first:
                for removed in old[group].keys() - items.keys():
                    changes[f"{name}/{group}/{removed}"] = {
                        "decision": "removed_from_edition",
                        "previous_sha256": digest_object(old[group][removed]),
                    }
            for identifier, row in items.items():
                key = f"{name}/{group}/{identifier}"
                review = None
                if row != old[group].get(identifier):
                    if not requested.get(key):
                        raise ValueError(f"Missing curation review for {key}")
                    review = checked_review(root, c, requested[key], key, row, checked_parses, horizon)
                    verify_scope(key, row, group, review)
                    changes[key] = {field: value for field, value in review.items() if field != "allowed"}
                if group == "items":
                    verify_mapping(c, row, events, review, new["items"], horizon)
    if requested.keys() - changes.keys():
        raise ValueError("Draft contains approvals outside the changed record scope")
    return atlas, changes
