"""Bind local atlas activity to the exact archived report and its references."""

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from juya.content_workspace import IntegrityFailure, digest_object
from juya.curation import records, texts
from juya.parse_integrity import content_errors
from juya.remote_content import archived_label, legacy_fork_url
from juya.source_index import check_safe, report_id, source_url

SELECTION_FORMAT = "juya-report-activity-selection-1"
GROUPS = {
    "models": ("模型演化", "node", {"Model", "ModelServing"}),
    "products": ("产品演化", "node", {"Product", "Framework"}),
    "engineering": ("技术范式", "observation", {"EngineeringObservation", "Protocol"}),
}
MATERIALS = {"技术论文", "研究结果", "研究方向", "工程实践", "协议规范", "评测方法", "产品功能"}


def combine_selections(selections: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep earlier frozen reports while focusing the review on the latest batch."""
    if any(selection.get("format") != SELECTION_FORMAT for selection in selections):
        raise ValueError("Unrecognized local atlas activity selection")
    latest = selections[-1]
    if len(selections) == 1:
        return latest
    return {
        **latest,
        "earlier_parse_ids": [key for selection in selections[:-1] for key in selection["parse_ids"]],
        "items": [item for selection in selections for item in selection["items"]],
        "historical": [item for selection in selections for item in selection.get("historical", [])],
        "tracks": {
            group: [track for selection in selections for track in selection.get("tracks", {}).get(group, [])]
            for group in ("models", "products")
        },
    }


def historical_previews(
    atlas: dict[str, Any], tracks: dict[str, dict[str, Any]], selection: dict[str, Any]
) -> list[dict[str, Any]]:
    """Resolve a dated, locally registered reference for each unpublished preview."""
    originals = {group: records(atlas[group]["items"], group) for group in ("models", "products")}
    previews = []
    for identifier, item in records(selection.get("historical", []), "history preview").items():
        group = item.get("collection")
        track = tracks.get(group, {}).get(item.get("track"))
        source_group = item.get("reference_collection")
        reference = originals.get(source_group, {}).get(item.get("reference_id"))
        time = (reference or {}).get("time") or {}
        sources = [
            source
            for source in (reference or {}).get("sources", [])
            if source_url(source["url"]) == item.get("reference_url")
        ]
        if (
            not identifier.startswith("history-preview-")
            or group not in originals
            or item.get("kind") not in GROUPS[group][2]
            or identifier in originals[group]
            or reference is None
            or not track
            or track.get("organization") != reference["organization"]
            or not texts(item, ("title", "english", "summary", "action"))
            or len(item["summary"]) > 160
            or time.get("precision") not in {"year", "month", "day"}
            or not time.get("value", "").startswith("2025")
            or len(sources) != 1
            or item.get("reference_sha256") != digest_object(reference)
        ):
            raise ValueError(f"Invalid history preview or saved reference: {identifier}")
        node = {
            key: item[key]
            for key in (
                "id",
                "collection",
                "track",
                "kind",
                "title",
                "english",
                "summary",
                "action",
                "modalities",
                "scenarios",
            )
            if key in item
        }
        previews.append(
            {
                **node,
                "status": "史料待审",
                "organization": reference["organization"],
                "time": time,
                "sources": sources,
                "reference_edition": atlas[source_group]["edition"],
                "reference_id": reference["id"],
                "atlas_path": f"/{group}?" + urlencode({"node": identifier, "content": "historical"}),
            }
        )
    return sorted(previews, key=lambda node: (node["time"]["value"], node["id"]))


def build_activity(
    root: Path, c: sqlite3.Connection, atlas: dict[str, Any], selection: dict[str, Any]
) -> dict[str, Any]:
    if selection.get("format") != SELECTION_FORMAT:
        raise ValueError("Unrecognized local atlas activity selection")
    tracks = {group: records(atlas[group]["tracks"], group) for group in GROUPS}
    added = {group: selection.get("tracks", {}).get(group, []) for group in ("models", "products")}
    for group, additions in added.items():
        for key, track in records(additions, group).items():
            if key in tracks[group] or not texts(track, ("label", "organization", "kind")):
                raise ValueError(f"Invalid added activity track: {key}")
            tracks[group][key] = track
    concepts = {row["id"]: row for row in atlas["engineering"]["concepts"]}
    batch = selection.get("parse_ids")
    earlier = selection.get("earlier_parse_ids", [])
    if (
        not isinstance(batch, list)
        or not batch
        or not isinstance(earlier, list)
        or any(not isinstance(key, str) for key in batch + earlier)
        or len(set(batch + earlier)) != len(batch + earlier)
    ):
        raise ValueError("Activity requires the exact batch parse IDs")
    archive = {
        report_id(row["result_id"], row["item_id"]): row
        for row in c.execute(
            "SELECT n.result_id,n.item_id,n.title,i.issue_date,p.status,v.url,v.sha256 "
            "FROM news_revisions n JOIN parsed_issues p ON p.id=n.result_id "
            "JOIN issues i ON i.id=p.issue_id JOIN versions v ON v.id=p.version_id"
        )
    }
    rows = records(selection.get("items"), "activity")
    batch_rows = [key for key, row in archive.items() if row["result_id"] in batch]
    earlier_rows = [key for key, row in archive.items() if row["result_id"] in earlier]
    batch_dates = sorted({archive[key]["issue_date"] for key in batch_rows})
    if {archive[key]["result_id"] for key in batch_rows + earlier_rows} != set(batch + earlier):
        raise ValueError("Activity batch includes an unknown or empty parse")
    nodes: list[dict[str, Any]] = []
    used: set[tuple[str, str, str, str]] = set()
    affected = set(batch + earlier)
    for identifier, item in rows.items():
        group = item.get("collection")
        material = item.get("material")
        track = tracks.get(group, {}).get(item.get("track"))
        row = archive.get(item.get("report_id", ""))
        if (
            not identifier.startswith("report-")
            or group not in GROUPS
            or not track
            or not row
            or row["status"] not in {"success", "partial"}
            or not texts(item, ("title", "english", "summary", "action", "organization"))
            or len(item["summary"]) > 160
            or not source_url(row["url"])
            or not "2025-01-01" <= row["issue_date"] <= "2026-12-31"
        ):
            raise ValueError(f"Invalid chart activity or archive link: {identifier}")
        label, param, kinds = GROUPS[group]
        if item.get("kind") not in kinds or (
            track.get("organization") and track["organization"] != item["organization"]
        ):
            raise ValueError(f"Activity has incompatible identity or entity layer: {identifier}")
        association = track["label"]
        if group == "engineering":
            concept = concepts.get(item.get("concept"))
            if not concept or concept["track"] != track["id"] or material not in MATERIALS:
                raise ValueError(f"Missing established engineering concept or material type: {identifier}")
            association = concept["title"]
        identity = (group, item["report_id"], item["english"].casefold(), item["action"])
        if identity in used:
            raise ValueError(f"Duplicate activity: {identifier}")
        used.add(identity)
        affected.add(row["result_id"])

        source_title = (
            archived_label(item["report_id"], row["issue_date"], item["english"], "")
            if legacy_fork_url(row["url"])
            else row["title"]
        )
        sources = [{"display_title": source_title, "url": row["url"], "kind": "橘鸦日报"}]
        upstream = item.get("upstream")
        if upstream is not None:
            if (
                not isinstance(upstream, dict)
                or not texts(upstream, ("url", "display_title"))
                or not source_url(upstream["url"])
            ):
                raise ValueError(f"Invalid upstream link: {identifier}")
            if not c.execute(
                "SELECT 1 FROM source_links WHERE result_id=? AND item_id=? AND url=? "
                "AND role IN ('primary','related','inline')",
                (row["result_id"], row["item_id"], upstream["url"]),
            ).fetchone():
                raise ValueError(f"Upstream is not linked to the exact parsed report: {identifier}")
            sources.append({**upstream, "kind": "日报引文"})
        node = {
            key: item[key]
            for key in (
                "id",
                "collection",
                "report_id",
                "track",
                "kind",
                "organization",
                "title",
                "english",
                "summary",
                "action",
                "modalities",
                "scenarios",
                "concept",
                "material",
            )
            if key in item
        }
        route = "paradigms" if group == "engineering" else group
        node.update(
            time={"value": row["issue_date"], "precision": "day", "role": "报道日期"},
            status="研究线索" if material in {"技术论文", "研究结果", "研究方向"} else "日报报道",
            association=association,
            category=track.get("category", label),
            group=label,
            atlas_path=f"/{route}?" + urlencode({param: identifier}),
            sources=sources,
        )
        nodes.append(node)

    if errors := content_errors(root, c, parse_ids=tuple(sorted(affected))):
        raise IntegrityFailure("; ".join(errors))
    result = {
        "items": sorted(nodes, key=lambda node: (node["time"]["value"], node["id"])),
        "tracks": added,
        "batch_report_ids": sorted(batch_rows),
        "start_date": batch_dates[0],
        "end_date": batch_dates[-1],
        "input_shas": sorted({row["sha256"] for row in archive.values() if row["result_id"] in affected}),
    }
    if earlier_rows:
        result["earlier_report_ids"] = sorted(earlier_rows)
    if previews := historical_previews(atlas, tracks, selection):
        result["historical"] = previews
    check_safe(result)
    return {**result, "edition": digest_object(result)}


def activity_diff(activity: dict[str, Any]) -> str:
    lines = [
        "# JUYA V2.1-C 图谱内容差异",
        "",
        f"资讯动态版次 `{activity['edition']}`。",
        "日期为橘鸦日报期日。上游引文沿用对应归档条目中的链接。",
    ]
    for key, (name, _, _) in GROUPS.items():
        nodes = [node for node in activity["items"] if node["collection"] == key]
        lines.extend(("", f"## {name} · {len(nodes)} 条", ""))
        for node in reversed(nodes):
            sources = []
            for source in node["sources"]:
                title = source["display_title"].replace("[", r"\[").replace("]", r"\]")
                sources.append(f"[{title}](<{source['url']}>)")
            category = node.get("material", node["category"])
            lines.append(
                f"- {node['time']['value']} · **{node['title']}** · {node['organization']} / "
                f"{node['association']} · {category} / {node['action']} · {node['status']}。"
                f"{node['summary']} " + " · ".join(sources)
            )
    if previews := activity.get("historical"):
        lines.extend(("", f"## 2025 史料待审 · {len(previews)} 条", ""))
        for node in reversed(previews):
            source = node["sources"][0]
            lines.append(
                f"- {node['time']['value']}（{node['time']['role']}） · **{node['title']}** · "
                f"{node['organization']} / {node['action']}。{node['summary']} "
                f"[原始资料](<{source['url']}>), 登记项 `{node['reference_id']}`。"
            )
    return "\n".join(lines) + "\n"
