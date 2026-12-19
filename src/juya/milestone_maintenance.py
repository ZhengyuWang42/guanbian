"""Apply explicitly reviewed milestones to the current frozen Atlas assets."""

from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

from filelock import FileLock

from juya.content_workspace import (
    IntegrityFailure,
    check_frozen_identity,
    digest_object,
    read_object,
    save_json,
)
from juya.knowledge_maintenance import checked_source
from juya.source_index import check_safe, source_url

FIELDS = {
    "history_preview": "history-preview",
    "product_history": "product-history",
    "presentation": "presentation",
}
LEGACY_DIRECTION = "智能体及机器人"


def apply_history_directions(
    atlas: dict[str, Any], knowledge: dict[str, Any], change: dict[str, Any]
) -> None:
    articles = {row["target"]: row for row in knowledge["articles"] if row["kind"] == "history"}
    milestones = {row["milestone_id"]: row["category"] for row in atlas["history"]["items"]}
    directions = change["order"]
    if len(directions) != len(set(directions)) or LEGACY_DIRECTION in directions:
        raise ValueError("History direction order must contain distinct current directions")
    previous = knowledge.get("history_directions", {})
    assignments = dict(previous.get("assignments", {}))
    legacy_ids = set(previous.get("legacy_ids", []))
    for identifier, row in change["assignments"].items():
        milestone = milestones.get(identifier)
        article = articles.get(identifier)
        if (not milestone and not article) or not row["reason"].strip() or row["direction"] not in directions:
            raise ValueError(f"Invalid reviewed history classification: {identifier}")
        if row.get("milestone_before") != milestone or row.get("article_before") != (article or {}).get(
            "domain"
        ):
            raise IntegrityFailure(f"History classification differs from reviewed base: {identifier}")
        if LEGACY_DIRECTION in (milestone, (article or {}).get("domain")):
            legacy_ids.add(identifier)
        if article:
            article["domain"] = row["direction"]
        if milestone:
            assignments[identifier] = row["direction"]
    if any(
        assignments.get(identifier, direction) not in directions
        for identifier, direction in milestones.items()
    ) or any(row.get("time") and row["domain"] not in directions for row in articles.values()):
        raise ValueError("A dated history entry has no current direction")
    knowledge["history_directions"] = {
        "order": directions,
        "assignments": assignments,
        "legacy_ids": sorted(legacy_ids),
    }


def append_readings(knowledge: dict[str, Any], changes: list[dict[str, Any]], receipts: Path | None) -> None:
    for change in changes:
        article = deepcopy(change["article"])
        if (
            receipts is None
            or not change["observations"]
            or any(
                row["id"] == article["id"]
                or (row["kind"], row["target"]) == (article["kind"], article["target"])
                for row in knowledge["articles"]
            )
        ):
            raise ValueError(f"New reading requires its own identity and evidence: {article['id']}")
        article["sources"] = [
            checked_source(row, receipts, knowledge["edition"]) for row in change["observations"]
        ]
        keys = {source["key"] for source in article["sources"]}
        if any(
            not set(chapter["citations"]) <= keys for chapter in article.get("depth", {}).get("chapters", [])
        ):
            raise ValueError(f"Unbound citation in new reading: {article['id']}")
        if group := change.get("technology_group"):
            if article["kind"] != "technology":
                raise ValueError("A technology group requires a technology reading")
            knowledge["technology_groups"].setdefault(group, []).append(article["target"])
        knowledge["articles"].append(article)


def reviewed_importance(nodes: list[dict[str, Any]], edition: str) -> dict[str, Any]:
    """Keep historical plans replayable. New daily nodes need a separate editorial verdict."""
    decisions: dict[str, Any] = {}
    if int(edition.removeprefix("v210-")) <= 10:
        return decisions
    for change in nodes:
        node = change["node"]
        domain = change["domain"]
        review = change.get("importance_review") or {}
        category = review.get("category")
        reason = review.get("reason")
        if (
            category not in ("ordinary", "lineage", "field")
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise ValueError(f"Missing importance review for {node['id']}")
        if category == "ordinary":
            continue
        if not change.get("observations") or node.get("report_id"):
            raise ValueError(f"Unverified milestone input: {node['id']}")
        decisions.setdefault(domain, {})[node["id"]] = dict(action="add", category=category, reason=reason)
    return decisions


def curate(
    snapshot: Path,
    plan: Path,
    knowledge_file: Path,
    output: Path,
    *,
    receipts: Path | None = None,
    execute: bool,
) -> dict[str, Any]:
    atlas = read_object(snapshot)["atlas"]
    draft = read_object(plan)
    check_safe(draft)
    edition = draft["edition"]
    date.fromisoformat(draft["as_of"])
    knowledge = read_object(knowledge_file)
    if (
        draft["format"] != "juya-atlas-milestones-1"
        or not isinstance(edition, str)
        or not edition.startswith("v210-")
        or not edition.removeprefix("v210-").isdigit()
        or knowledge["edition"] != "knowledge-" + edition
        or knowledge["previous_edition"] != atlas["knowledge"]["edition"]
        or any(digest_object(atlas[key]) != draft["base_sha256"][key] for key in FIELDS)
    ):
        raise ValueError("Curation requires the exact reviewed base and paired chapter edition")
    if int(edition.removeprefix("v210-")) > 10:
        expected = reviewed_importance(draft["nodes"], edition)
        for change in draft["nodes"]:
            domain, key = change["domain"], change["node"]["id"]
            if draft["importance"].get(domain, {}).get(key) != expected.get(domain, {}).get(key):
                raise ValueError(f"Importance differs from review: {key}")
    preview = atlas["history_preview"]
    products = atlas["product_history"]
    presentation = atlas["presentation"]
    append_readings(knowledge, draft.get("readings", []), receipts)
    if change := draft.get("history_directions"):
        apply_history_directions(atlas, knowledge, change)
    for track in draft.get("technology_tracks", []):
        if any(
            row["id"] == track["id"]
            for row in atlas["engineering"]["tracks"] + preview["engineering"]["tracks"]
        ):
            raise ValueError(f"Technology track already exists: {track['id']}")
        preview["engineering"]["tracks"].append(track)
    if graph := draft.get("technology_graph"):
        concepts = atlas["engineering"]["concepts"] + preview["engineering"].get("concepts", [])
        ids = {row["id"] for row in concepts}
        known = {row["target"] for row in knowledge["articles"] if row["kind"] == "technology"}
        for concept in graph["concepts"]:
            if concept["id"] in ids or concept["id"] not in known:
                raise ValueError(f"Graph concept must have a distinct technology reading: {concept['id']}")
            ids.add(concept["id"])
        if any({row["from"], row["to"]} - ids or not row["basis"] for row in graph["relations"]):
            raise ValueError("Graph relation needs known endpoints and a stated basis")
        for field in ("concepts", "relations"):
            preview["engineering"].setdefault(field, []).extend(graph[field])
    collections = {
        "model": preview["models"]["items"],
        "technology": preview["engineering"]["timeline"],
        "product": products["items"],
    }
    impact = {row["report"]: row for row in knowledge["research"]["impact"]}
    edited: set[str] = set()
    for change in draft["nodes"]:
        domain, node = change["domain"], deepcopy(change["node"])
        if node["id"] in edited:
            raise ValueError(f"Repeated editorial node: {node['id']}")
        edited.add(node["id"])
        observations = change.get("observations", [])
        if not observations or receipts is None:
            raise ValueError(f"Reviewed original bytes required for {node['id']}")
        verified = [checked_source(row, receipts, edition) for row in observations]
        if not {row["url"] for row in verified} <= {row["url"] for row in node["sources"]}:
            raise ValueError(f"Source is not linked to {node['id']}")
        existing = next((item for item in collections[domain] if item["id"] == node["id"]), None)
        if existing is not None and change.get("prior_sha256") != digest_object(existing):
            raise IntegrityFailure(f"Node already has a different editorial identity: {node['id']}")
        if existing is None and change.get("prior_sha256"):
            raise IntegrityFailure(f"Missing reviewed prior node: {node['id']}")
        if not node["sources"] or not all(source_url(ref["url"]) for ref in node["sources"]):
            raise ValueError(f"Evidence missing for {node['id']}")
        if existing is None:
            collections[domain].append(node)
        else:
            collections[domain][collections[domain].index(existing)] = node
        if generation := change.get("generation"):
            if domain != "model" or generation["anchor"] != node["id"]:
                raise ValueError("A generation requires its matching model anchor")
            identity = node["model"]["generation"]
            model_knowledge = preview["model_knowledge"]
            prior = model_knowledge["generations"].get(identity)
            if prior is not None and prior["anchor"] != node["id"]:
                raise IntegrityFailure(f"Generation anchor would be overwritten: {identity}")
            model_knowledge["linked_nodes"][node["id"]] = node["model"]
            model_knowledge["generations"][identity] = generation
        if report := change.get("report"):
            entry = impact[report]
            if entry["official"]["url"] not in {ref["url"] for ref in node["sources"]}:
                raise ValueError("Report association does not match the verified chapter source")
            if domain == "model":
                preview["daily_associations"].append(
                    {
                        "report": report,
                        "model": node["id"],
                        "source": entry["official"]["url"],
                        "news_id": report.rsplit("-", 1)[1],
                        "issue_date": entry["issue_date"],
                    }
                )
            elif domain == "product":
                products["daily_associations"].append(
                    {
                        "report": report,
                        "node": node["id"],
                        "product": node["product"]["product_id"],
                        "source": entry["official"]["url"],
                        "news_id": report.rsplit("-", 1)[1],
                        "issue_date": entry["issue_date"],
                    }
                )
        if feature := change.get("feature"):
            if domain != "product" or feature["node"] != node["id"]:
                raise ValueError("A product feature requires its matching product stage")
            article = next(row for row in knowledge["articles"] if row["id"] == feature["article"])
            group = next(row for row in article["features"] if row["id"] == feature["id"])
            if node["product"]["product_id"] != group["product"]:
                raise ValueError("Product feature is linked to a different software identity")
            event = {
                "node": node["id"],
                "time": node["time"],
                "title": node["title"],
                "scope": node["product"]["scope"],
                "description": node["summary"],
                "url": node["sources"][0]["url"],
            }
            existing_event = next((row for row in group["events"] if row["node"] == node["id"]), None)
            if existing_event is not None:
                if existing is None:
                    raise IntegrityFailure("A feature row already links to an absent prior node")
                group["events"][group["events"].index(existing_event)] = event
            else:
                group["events"].append(event)

    for edit in draft.get("chapters", []):
        if receipts is None:
            raise ValueError("Reviewed original bytes required for a chapter revision")
        article = next(row for row in knowledge["articles"] if row["id"] == edit["article"])
        chapter = next(row for row in article["depth"]["chapters"] if row["id"] == edit["chapter"])
        if digest_object(chapter) != edit["prior_sha256"] or not edit["text"].strip():
            raise IntegrityFailure(f"Chapter differs from the reviewed version: {edit['chapter']}")
        sources = [checked_source(row, receipts, knowledge["edition"]) for row in edit["observations"]]
        if not sources or {source["key"] for source in sources} & {ref["key"] for ref in article["sources"]}:
            raise ValueError("A chapter revision requires distinct original sources")
        for source in sources:
            article["sources"].append(source)
            chapter["citations"].append(source["key"])
        block = {"type": "paragraph", "text": edit["text"]}
        before = None
        if (index := edit.get("replace_block")) is None:
            chapter["blocks"].insert(0, block)
        else:
            if not isinstance(index, int) or not 0 <= index < len(chapter["blocks"]):
                raise ValueError("Invalid reviewed replacement position")
            original = chapter["blocks"][index]
            if original["type"] != "paragraph":
                raise ValueError("A paragraph replacement must retain other block types")
            before = original["text"]
            chapter["blocks"][index] = block
        knowledge["research"]["revisions"].append(
            {
                "article": article["id"],
                "chapter": chapter["id"],
                "title": chapter["title"],
                "before": before,
                "after": edit["text"],
                "reason": edit["reason"],
                "state": "本地策展修订",
                "previous_edition": knowledge["previous_edition"],
                "edition": knowledge["edition"],
                "source": sources[0]["url"],
                "related_sources": [source["url"] for source in sources[1:]],
                "source_observed_at": max(source["accessed_on"] for source in sources),
                "recorded_at": draft["as_of"],
                "timeline": False,
            }
        )

    nodes = {
        "history": {
            **{row["target"]: row for row in knowledge["articles"] if row["kind"] == "history"},
            **{row["milestone_id"]: row for row in atlas["history"]["items"]},
        },
        "model": {row["id"]: row for row in [*atlas["models"]["items"], *collections["model"]]},
        "technology": {
            row["id"]: row
            for row in [
                *atlas["engineering"]["observations"],
                *preview["engineering"]["observations"],
                *collections["technology"],
            ]
        },
        "product": {row["id"]: row for row in collections["product"]},
    }
    audited: dict[str, dict[str, Any]] = {}
    changes = []
    for domain, previous in presentation["stars"].items():
        decisions = draft["importance"].get(domain, {})
        audited[domain] = {}
        for identifier, decision in {**dict.fromkeys(previous), **decisions}.items():
            row = nodes[domain][identifier]
            old = previous.get(identifier)
            time = row.get("time")
            if decision is not None and decision["action"] == "remove":
                if old is None:
                    raise ValueError(f"Missing prior important node: {identifier}")
                del previous[identifier]
                reason, category = decision["reason"], None
            else:
                if not time or time["precision"] not in ("day", "month", "year") or row.get("report_id"):
                    raise ValueError(f"No date-qualified original node for milestone {identifier}")
                reason = decision["reason"] if decision else old
                category = (
                    decision["category"] if decision else draft["retained_categories"][domain][identifier]
                )
                if category not in ("field", "lineage"):
                    raise ValueError(f"Unrecognized milestone category: {identifier}")
                previous[identifier] = reason
            sources = [ref["url"] for ref in row.get("sources", []) if source_url(ref.get("url"))]
            if not sources:
                counterpart: dict[str, Any] = next(
                    (item for item in knowledge["articles"] if item["target"] == identifier), {}
                )
                sources = [ref["url"] for ref in counterpart.get("sources", []) if source_url(ref.get("url"))]
            if not sources or not reason:
                raise ValueError(f"Missing evidence or decision basis for {identifier}")
            record = {
                "id": identifier,
                "domain": domain,
                "title": row["title"],
                "time": time,
                "category": category,
                "reason": reason,
                "sources": sources,
                "action": "remove" if category is None else "retain" if old else "add",
            }
            changes.append(record)
            if category is not None:
                audited[domain][identifier] = {"category": category, "sources": sources}

    presentation.update(edition="presentation-" + edition, as_of=draft["as_of"], milestones=audited)
    for item, prefix in ((preview, "history-preview"), (products, "product-history")):
        item.update(previous_edition=item["edition"], edition=prefix + "-" + edition)
    assets = {key: atlas[key] for key in FIELDS} | {"knowledge": knowledge}
    manifest = {
        "format": "juya-curated-atlas-1",
        "edition": edition,
        "as_of": draft["as_of"],
        "assets": {
            key: {"edition": value["edition"], "sha256": digest_object(value)}
            for key, value in assets.items()
        },
    }
    results = {
        "ok": True,
        "status": "preview",
        "manifest": manifest,
        "node_changes": draft["nodes"],
        "chapter_changes": draft.get("chapters", []),
        "importance": changes,
    }
    check_safe(assets)
    frozen_files = {value["edition"] + ".json": value for value in assets.values()}
    frozen_files["atlas-curation-" + edition + ".json"] = manifest
    for filename, value in frozen_files.items():
        check_frozen_identity(filename, value)
    if execute:
        if not output.is_dir():
            raise ValueError("Select an existing freeze output directory")
        files = {output / name: value for name, value in frozen_files.items()}
        with FileLock(str(output / (".curation-" + edition + ".lock")), timeout=20):
            for path, value in files.items():
                if path.exists() and read_object(path) != value:
                    raise IntegrityFailure(f"An existing freeze would be replaced: {path.name}")
            created = [path for path in files if not path.exists()]
            for path in created:
                save_json(path, files[path])
            results["status"] = "applied" if created else "reused"
    return results
