"""Model catalogue classification and evidence-scoped review projections."""

import re
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

Record = dict[str, Any]
MODEL_ROLES = {"model", "variant"}
ROLE_LABELS = {
    "model": "独立型号",
    "variant": "具体变体",
    "generation": "代际概括",
    "distribution": "权重分发",
    "api_snapshot": "API 快照",
    "api_alias": "API 别名",
    "service": "模型服务",
    "component": "配套组件",
    "research": "技术研究",
    "product_mode": "产品模式",
    "navigation": "目录导航",
    "observation": "关联观察",
    "duplicate": "同型号原记录",
    "pending": "归属待核",
}
PARAMETER_LABELS = {
    "disclosed": "官方披露",
    "label": "型号口径",
    "unverified": "待核实",
    "undisclosed": "未公开",
}
_SIZE = r"(?:0|[1-9]\d*)(?:[._]\d+)?[MBT]"
_MOE = re.compile(rf"(?:^|[-_ ])({_SIZE})[-_]A({_SIZE})(?=$|[-_ ])", re.I)
_DENSE = re.compile(rf"(?:^|[-_ ])({_SIZE})(?=$|[-_ ])", re.I)
_ACTIVE = re.compile(rf"(?:^|[-_ ])A({_SIZE})(?=$|[-_ ])", re.I)
_CONTEXT_SUFFIX = re.compile(r"-(?:instruct|chat|base|it|thinking)[-_]\d+[km](?=$|[-_])", re.I)
_COMPONENT = re.compile(
    r"tokenizer|^(?:dflash_|dspark_|eagle3_|sae-res-|gemma-scope(?:-|$))|"
    r"^(?:glm-4-voice-decoder|consistency-decoder|moonvit-so-400m|ssvae)$",
    re.I,
)
_PACK = re.compile(
    r"[-_](?:qat[-_].+|gguf.*|awq.*|gptq.*|mlx.*|int[48].*|fp8.*|bf16.*|w[48]a\d+.*|"
    r"keras|pytorch|flax|tflite|(?:sfp-)?cpp|tgi|hf|sat|litert(?:-.+)?)$",
    re.I,
)


def navigation_entry(name: str, url: str) -> bool:
    path = urlsplit(url).path.rstrip("/").removesuffix(".md")
    return path in {"/api/docs/models/compare", "/api/docs/models/all"} or name.casefold() == "compare models"


def component_entry(name: str) -> bool:
    return bool(_COMPONENT.search(name))


def parameter_label(name: str) -> str:
    """Parse a declared model's name. The caller must establish model identity first."""
    if component_entry(name):
        return ""
    clean = _CONTEXT_SUFFIX.sub("", name.translate(str.maketrans("‑–−", "---")))
    # Recognize spellings such as Qwen‑1_8B without treating release digits like 2507 as a scale.
    clean = clean.upper()
    if pair := _MOE.search(clean):
        total, active = (value.replace("_", ".") for value in pair.groups())
        return f"{total} 总／{active} 激活（型号口径）"
    if size := _DENSE.search(clean):
        return size[1].replace("_", ".") + "（型号口径）"
    if active_only := _ACTIVE.search(clean):
        return active_only[1].replace("_", ".") + " 激活（型号口径，总量待核）"
    return ""


def distribution_stem(name: str) -> str:
    """Find the exact publisher identifier to check for a known distribution suffix."""
    return _PACK.sub("", name, count=1)


def record_role(row: Record) -> str:
    if role := row.get("model", {}).get("role"):
        return str(role)
    if row.get("report_id") or row.get("status") in ("研究线索", "报道线索"):
        return "observation"
    return "service" if row["kind"] == "ModelServing" else "model"


def distribution_path(identifier: str, rows: dict[str, Record]) -> list[str]:
    """Follow the recorded packaging edges to a concrete model of the same publisher."""
    organization = rows[identifier]["organization"]
    seen = {identifier}
    path: list[str] = []
    target = rows[identifier]["model"].get("parent_id")
    while target:
        if target in seen:
            raise ValueError(f"Distribution cycle at {identifier}: {target}")
        row = rows.get(target)
        if row is None or row["organization"] != organization:
            raise ValueError(f"Unknown or foreign distribution parent at {identifier}: {target}")
        seen.add(target)
        path.append(target)
        role = record_role(row)
        if role in MODEL_ROLES:
            return path
        notes = row.get("model", {})
        target = (
            notes.get("parent_id")
            if role == "distribution"
            else notes.get("canonical_id")
            if role == "duplicate"
            else None
        )
    raise ValueError(f"Distribution has no concrete model: {identifier}")


def catalogue_rows(preview: Record, base: list[Record], activity: Record | None = None) -> list[Record]:
    """Project the same input layers as the model page, including recorded identity roles."""
    linked = preview["model_knowledge"]["linked_nodes"]
    layers = (
        ("atlas_base", base),
        ("history_preview", preview["models"]["items"]),
        ("report_activity", (activity or {}).get("items", [])),
        ("historical_activity", (activity or {}).get("historical", [])),
    )
    return [
        {
            **row,
            "catalogue_layer": layer,
            "model": {
                **row.get("model", {}),
                **({"role": "observation"} if row.get("report_id") else {}),
                **linked.get(row["id"], {}),
            },
        }
        for layer, rows in layers
        for row in rows
        if row.get("collection", "models") == "models"
    ]


def catalogue_scope(snapshot: Record) -> Record:
    """Reconcile the static live catalogue and the extra frozen activity layers by ID."""
    atlas = snapshot["atlas"]
    preview = atlas["history_preview"]
    activity = atlas.get("activity")
    live = catalogue_rows(preview, atlas["models"]["items"])
    offline = catalogue_rows(preview, atlas["models"]["items"], activity)

    def at_level(rows: list[Record], roles: set[str] | None) -> dict[str, Record]:
        result = {}
        for row in rows:
            role = record_role(row)
            if role == "duplicate" or (roles is not None and role not in roles):
                continue
            identifier = row["id"]
            if identifier in result:
                raise ValueError(f"Duplicate visible catalogue ID: {identifier}")
            result[identifier] = {
                "id": identifier,
                "name": row["english"],
                "organization": row["organization"],
                "role": role,
                "layer": row["catalogue_layer"],
                "time": row.get("time"),
                **({"report_id": row["report_id"]} if row.get("report_id") else {}),
                **({"reference_id": row["reference_id"]} if row.get("reference_id") else {}),
            }
        return result

    result: Record = {
        "history_edition": preview["edition"],
        "dataset_revision": snapshot["dataset_revision"],
        "activity_edition": activity["edition"] if activity else None,
        "layer_reasons": {
            "report_activity": "冻结导出选入的模型类日报观察，按报道日期显示。",
            "historical_activity": "冻结导出选入的独立 2025 史料待审记录，保留各自出处。",
        },
        "levels": {},
    }
    for level, roles in (("versions", MODEL_ROLES), ("materials", None)):
        formal, frozen = at_level(live, roles), at_level(offline, roles)
        if any(formal[key] != frozen[key] for key in formal.keys() & frozen.keys()):
            raise ValueError(f"Shared catalogue records differ at level: {level}")
        result["levels"][level] = {
            "live_count": len(formal),
            "offline_count": len(frozen),
            "live_only": [formal[key] for key in sorted(formal.keys() - frozen.keys())],
            "offline_only": [frozen[key] for key in sorted(frozen.keys() - formal.keys())],
        }
    return result


def history_maintenance(snapshot: Record, reviewed: Record | None = None) -> Record:
    atlas = snapshot["atlas"]
    preview = atlas["history_preview"]
    rows = catalogue_rows(preview, atlas["models"]["items"], atlas.get("activity"))

    def summary(row: Record) -> Record:
        return {
            "id": row["id"],
            "name": row["english"],
            "organization": row["organization"],
            "track": row["track"],
            "time": row.get("time"),
            "generation": row["model"].get("generation"),
            "sources": [source["url"] for source in row["sources"]],
        }

    versions = [row for row in rows if record_role(row) in MODEL_ROLES]
    unassigned = [
        summary(row)
        for row in versions
        if row["catalogue_layer"] == "history_preview" and not row["model"].get("generation")
    ]
    undated = [summary(row) for row in versions if not row.get("time")]
    repository = [summary(row) for row in versions if row["model"].get("date_basis") == "repository"]
    linked = []
    if reviewed:
        before = {
            row["id"]: row["model"].get("generation")
            for row in reviewed["atlas"]["history_preview"]["models"]["items"]
            if record_role(row) in MODEL_ROLES
        }
        linked = [
            summary(row)
            for row in versions
            if row["catalogue_layer"] == "history_preview"
            and row["id"] in before
            and not before[row["id"]]
            and row["model"].get("generation")
        ]

    by_id = {row["id"]: row for row in rows}
    chains = []
    for row in rows:
        if record_role(row) == "distribution":
            path = distribution_path(row["id"], by_id)
            if len(path) > 1:
                chains.append({**summary(row), "path": path})
    return {
        "edition": preview["edition"],
        "generation_scope": "V2.2 史料种子中的独立型号和具体变体",
        "date_scope": "离线完整版本目录",
        "new_generation_links": linked,
        "models_without_generation": unassigned,
        "models_without_date": undated,
        "repository_date_only": repository,
        "distribution_chains": chains,
        "continuing_topics": [
            "早期 API 上线、别名的历史指向、区域服务与退役",
            "没有直接证据或发布方尚未公开的技术属性",
        ],
    }


def quality_audit(old: Record, preview: Record, base: list[Record], activity: Record | None) -> Record:
    """Compare the complete preserved catalogue with the current review edition."""
    old_rows = {row["id"]: row for row in old["models"]["items"]}
    rows = preview["models"]["items"]
    current = {row["id"]: row for row in rows}
    if not old_rows.keys() <= current.keys():
        raise ValueError("The revised catalogue lost original node IDs")
    generations = preview["model_knowledge"]["generations"]
    linked = preview["model_knowledge"]["linked_nodes"]
    all_rows = catalogue_rows(preview, base, activity)
    counts = Counter(record_role(row) for row in all_rows)
    summary_counts = Counter(row["summary"] for row in old_rows.values())
    legacy_repeated = sum(count for text, count in summary_counts.items() if text and count > 1)
    coverage = {}
    organizations = list(dict.fromkeys(row["organization"] for row in rows))
    for organization in organizations:
        group = [row for row in all_rows if row["organization"] == organization]
        models = [row for row in group if record_role(row) in MODEL_ROLES]
        selected = [item for item in generations.values() if item["organization"] == organization]
        coverage[organization] = {
            "roles": dict(Counter(record_role(row) for row in group)),
            "generations": len(selected),
            "generation_fields": {
                field: sum(bool(item.get(field)) for item in selected)
                for field in (
                    "summary",
                    "architecture",
                    "training",
                    "comparison",
                    "capabilities",
                    "context",
                    "availability",
                )
            },
            "model_fields": {
                field: sum(bool(row.get("model", {}).get(field)) for row in models)
                for field in ("parameters", "architecture", "context", "comparison", "variant_note")
            },
            "parameters_by_basis": dict(
                Counter(row.get("model", {}).get("parameter_basis", "unverified") for row in models)
            ),
            "models_with_generation": sum(bool(row.get("model", {}).get("generation")) for row in models),
            "models_without_date": sum(not row.get("time") for row in models),
            "repository_date_only": sum(
                (row.get("time") or {}).get("role") == "模型仓库创建（HF 元数据）" for row in models
            ),
        }
    corrections = []
    for identifier, previous in old_rows.items():
        row = current[identifier]
        model = row["model"]
        before = {
            "kind": previous["kind"],
            "parameters": previous["model"].get("parameters"),
            "time": previous["time"],
        }
        after = {"kind": row["kind"], "parameters": model.get("parameters"), "time": row["time"]}
        if before == after and not model.get("canonical_id"):
            continue
        corrections.append(
            {
                "id": identifier,
                "name": row["english"],
                "organization": row["organization"],
                "before": before,
                "after": after | {"role": model["role"], "parameter_basis": model.get("parameter_basis")},
                "canonical_id": model.get("canonical_id"),
                "basis": model.get("basis"),
                "sources": [source["url"] for source in row["sources"]],
            }
        )
    reconciled = preview["catalog_reconciliation"]["reconciled"]
    original_exclusions = old["catalog_reconciliation"]["excluded"]
    if Counter(row["source"] for row in original_exclusions) != Counter(row["source"] for row in reconciled):
        raise ValueError("Original exclusion reconciliation must contain every prior entry exactly once")
    additions = [
        {
            "id": row["id"],
            "name": row["english"],
            "organization": row["organization"],
            "role": record_role(row),
            "time": row["time"],
            "sources": [source["url"] for source in row["sources"]],
        }
        for row in rows
        if row["id"] not in old_rows and record_role(row) in MODEL_ROLES
    ]
    dates = [row for row in corrections if row["before"]["time"] != row["after"]["time"]]
    return {
        "edition": preview["edition"],
        "previous_edition": old["edition"],
        "original_rows_retained": len(old_rows),
        "source_observations": len(preview["source_observations"]),
        "roles": dict(counts),
        "organizations": coverage,
        "generations": list(generations.values()),
        "original_generic_summary_repeats": legacy_repeated,
        "curated_version_notes": sum(bool(row["model"].get("variant_note")) for row in rows),
        "corrections": corrections,
        "model_additions": additions,
        "date_changes": dates,
        "newly_dated_originals": sum(
            row["before"]["time"] is None and row["after"]["time"] is not None for row in dates
        ),
        "identity_links": {key: value for key, value in linked.items() if value.get("canonical_id")},
        "reconciliation": dict(Counter(row["resolution"] for row in reconciled)),
        "remaining_scope": preview["remaining_scope"],
    }
