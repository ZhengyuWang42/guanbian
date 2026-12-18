"""Produce the review inventory from the same open history preview used by the atlas."""

from collections import Counter, defaultdict
from typing import Any

from juya.model_history import PARAMETER_LABELS, ROLE_LABELS, quality_audit


def quality_markdown(preview: dict[str, Any], baseline: dict[str, Any], atlas: dict[str, Any]) -> str:
    audit = quality_audit(baseline, preview, atlas["models"]["items"], atlas.get("activity"))
    roles = audit["roles"]
    resolution_labels = {
        "distribution": "已关联的权重分发",
        "component": "配套组件",
        "research_generation": "代际概括",
        "research_model": "论文模型或变体",
        "pending": "归属待核",
    }
    lines = [
        "# JUYA V2.2 模型历史内容对账",
        "",
        f"策展版次 {audit['edition']}，资料补查截至 {preview['observed_on']}（Asia/Shanghai）。",
        f"此前 {audit['original_rows_retained']} 条记录的 ID 和原始 URL 全部保留。"
        "日报与既有策展也保留其历史入口。",
        "",
        "统计范围为本包模型视图的现有记录。实际首发、API 发布、论文首次提交、仓库创建、快照编号日期及"
        "退役日期各按证据所支持的角色。模型角色是策展分类，正式事实资格另按账本审核。",
        "",
        "## 目录身份",
        "",
        "| 角色 | 记录数 |",
        "| --- | ---: |",
        *[f"| {label} | {roles.get(role, 0)} |" for role, label in ROLE_LABELS.items()],
        "",
        "## 主要代际与属性覆盖",
        "",
        "代际字段按各机构代表入口计数。具体型号有共性资料时继承代际说明，指标中的型号属性只计该型号直接字段。",
        "型号计数包含公开可证的论文规格；开放权重、分发与 API 可用性见各自证据。目录覆盖以已对账范围为准。",
        "",
        "| 机构 | 主要代际 | 有架构 | 有训练 | 有前代对照 | 有上下文 |"
        " 独立型号 / 具体变体 | 已关联代际 | 无日期 | 仅仓库创建 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for organization, group in audit["organizations"].items():
        fields = group["generation_fields"]
        kinds = group["roles"]
        lines.append(
            f"| {organization} | {group['generations']} | {fields['architecture']} | {fields['training']} | "
            f"{fields['comparison']} | {fields['context']} | "
            f"{kinds.get('model', 0)} / {kinds.get('variant', 0)} | {group['models_with_generation']} | "
            f"{group['models_without_date']} | {group['repository_date_only']} |"
        )
    lines.extend(
        [
            "",
            "| 机构 | 参数披露 | 型号口径 | 参数待核 | 未公开 | 型号直接上下文 | 具体差异说明 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for organization, group in audit["organizations"].items():
        counts = group["parameters_by_basis"]
        basis = " | ".join(str(counts.get(key, 0)) for key in PARAMETER_LABELS)
        lines.append(
            f"| {organization} | {basis} | {group['model_fields']['context']} | "
            f"{group['model_fields']['variant_note']} |"
        )
    lines.extend(
        [
            "",
            f"旧版有 {audit['original_generic_summary_repeats']} 条记录复用摘要。技术说明按代际维护，"
            f"记录层保留 {audit['curated_version_notes']} 条具体规格、用途或训练角色说明。",
            "",
            "原目录中确认参数未公开的记录标为「未公开」，其他缺证据的数值标为「待核实」。",
        ]
    )
    by_id = {row["id"]: row for row in atlas["models"]["items"] + preview["models"]["items"]}
    for organization in audit["organizations"]:
        lines.extend(["", f"### {organization}", ""])
        for generation in sorted(
            (row for row in audit["generations"] if row["organization"] == organization),
            key=lambda item: by_id[item["anchor"]]["time"]["value"],
        ):
            time = by_id[generation["anchor"]]["time"]
            source = generation["sources"][0]["url"]
            lines.append(
                f"- {time['value']} · {generation['title']}（{time['role']}）。"
                f"{generation['summary']} [原始资料](<{source}>)"
            )
    lines.extend(["", "## 新增模型与研究规格", ""])
    for row in audit["model_additions"]:
        time = row["time"]
        stamp = f"{time['value']} · {time['role']}" if time else "日期未明确"
        lines.append(f"- {row['organization']} · {row['name']} · {stamp}。 [原始资料](<{row['sources'][0]}>)")
    lines.extend(
        [
            "",
            "## 日期、类型与参数修订",
            "",
            "空白表示原目录缺失。编号内日期与公开日期同时保留时，详情会显示各自角色。",
            "",
            "| 记录 | 原角色 / 日期 / 参数 | 修订后角色 / 日期 / 参数 | 资料 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for row in audit["corrections"]:
        before, after = row["before"], row["after"]

        def cell(value: dict[str, Any], role: str) -> str:
            time = value["time"]
            stamp = f"{time['value']}（{time['role']}）" if time else "日期未明确"
            return " · ".join([role, stamp, value["parameters"] or "—"])

        lines.append(
            f"| {row['name']} | {cell(before, before['kind'])} | {cell(after, ROLE_LABELS[after['role']])} | "
            f"[原始资料](<{row['sources'][0]}>) |"
        )
    for identifier, link in audit["identity_links"].items():
        lines.append(f"\n- 原节点 `{identifier}` 关联当前节点 `{link['canonical_id']}`。{link['basis']}")
    lines.extend(["", "## 原 338 个未独立纳入标识", ""])
    for key, number in audit["reconciliation"].items():
        lines.append(f"- {resolution_labels[key]} {number} 条。")
    lines.extend(
        [
            "",
            "| 机构 | 原目录标识 | 当前归属 | 对应版本 ID | 资料 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for row in preview["catalog_reconciliation"]["reconciled"]:
        lines.append(
            f"| {row['organization']} | {row['name']} | {resolution_labels[row['resolution']]} | "
            f"`{row['model_id'] or row['node_id']}` | [原始资料](<{row['source']}>) |"
        )
    lines.extend(["", "## 仍须追溯的范围", ""])
    lines.extend(f"- {item}" for item in audit["remaining_scope"])
    return "\n".join(lines) + "\n"


def coverage_markdown(preview: dict[str, Any]) -> str:
    linked = preview.get("catalog_reconciliation", {}).get("existing", [])
    excluded = preview.get("catalog_reconciliation", {}).get("excluded", [])
    rows = preview["models"]["items"]
    groups: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[(row["organization"], row["track"])].append(row)
    base = Counter((row["organization"], row["track"]) for row in linked)
    skipped = Counter((row["organization"], row["track"]) for row in excluded)
    organizations = sorted({row["organization"] for row in rows})
    lines = [
        "# V2.2 七机构公开模型目录与覆盖对账",
        "",
        f"资料观察截至 {preview['observed_on']}（Asia/Shanghai）。版本 {preview['edition']}。",
        "",
        "统计分母是本版已整理的公开目录条目。一个底层版本和厂方列出的独立 API 快照分别计数。"
        "有直接依据的同一模型记录去重，量化打包、配套仓库及未取得对应版本出处的条目列在末尾。"
        "仓库创建、论文、公告、API 更新与服务退役各用原时间角色。"
        "表内参数按原公告、论文或明确标注的型号口径展示。",
        "",
        "## 机构覆盖",
        "",
        "| 机构 | 发现并整理 | 新增 | 沿用既有条目 | 未纳入 | 新增日期待定 | 新增参数待核 | 可定位时间窗口 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for org in organizations:
        items = [r for r in rows if r["organization"] == org]
        times = sorted(row["time"]["value"] for row in items if row["time"])
        retained = sum(num for key, num in base.items() if key[0] == org)
        deferred = sum(num for key, num in skipped.items() if key[0] == org)
        lines.append(
            f"| {org} | {len(items) + retained + deferred} | {len(items)} | {retained} | {deferred} | "
            f"{len(items) - len(times)} | {sum(not row['model'].get('parameters') for row in items)} | "
            f"{times[0]} 至 {times[-1]} |"
        )
    lines.extend(
        [
            "",
            "## 家族及能力轨",
            "",
            "| 机构 | 家族或展示轨 | 新增模型 | 新增服务 | 原条目 | 待核或分发变体 | 日期待定 | 参数待核 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for key in sorted(groups.keys() | base.keys() | skipped.keys()):
        org, family = key
        models = groups.get(key, [])
        services = sum(row["kind"] == "ModelServing" for row in models)
        label = models[0]["model"]["series"] if models else family
        lines.append(
            f"| {org} | {label} | {len(models) - services} | {services} | {base[key]} | {skipped[key]} | "
            f"{sum(not row['time'] for row in models)} | "
            f"{sum(not row['model'].get('parameters') for row in models)} |"
        )
    lines.extend(["", "## 官方目录与观察范围", ""])
    for record in preview["source_observations"]:
        if record["key"].startswith("direct-") or not record.get("sha256"):
            continue
        size = f" · {record['entries']} 条目录记录" if "entries" in record else ""
        scope = " · 返回清单有下一页，本版选用专门模型目录" if record.get("next_page") else ""
        lines.append(
            f"- {record['publisher']} · {record['key']}{size}{scope}。 [原始目录](<{record['url']}>)"
        )
    lines.extend(["", "## 仍须追溯的历史范围", ""])
    lines.extend(f"- {item}" for item in preview.get("remaining_scope", []))
    lines.extend(["", "## 新增模型及服务", ""])
    for org in organizations:
        lines.extend(
            [
                f"### {org}",
                "",
                "| 名称 | 模型或服务 | 时间 / 角色 | 参数量 | 技术与用途 | 模型家族 | 资料 |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        group = [row for row in rows if row["organization"] == org]
        for row in group:
            clock = row["time"]
            time = f"{clock['value']} · {clock['role']}" if clock else "日期待定"
            note = row["model"]
            links = " · ".join(f"[{source['kind']}](<{source['url']}>)" for source in row["sources"])
            kind = "服务" if row["kind"] == "ModelServing" else "模型"
            lines.append(
                f"| {row['english']} | {kind} | {time} | {note.get('parameters', '未公开')} | "
                f"{row['summary']} | {note['series']} | {links} |"
            )
        lines.append("")
    lines.extend(["## 沿用既有节点", ""])
    for row in linked:
        lines.append(
            f"- {row['organization']} · {row['name']}（{row['id']}）。 [对账资料](<{row['source']}>)"
        )
    lines.extend(
        ["", "## 已发现但未单独纳入", "", "| 机构 | 目录标识 | 原因 | 资料 |", "| --- | --- | --- | --- |"]
    )
    for row in excluded:
        lines.append(
            f"| {row['organization']} | {row['name']} | {row['reason']} | [原始资料](<{row['source']}>) |"
        )
    lines.extend(["", "## 产品与技术范式增量", ""])
    for group in (preview["products"]["items"], preview["engineering"]["observations"]):
        for row in group:
            lines.append(
                f"- {row['time']['value']} · {row['title']} · {row['time']['role']}。{row['summary']} "
                f"[原始资料](<{row['sources'][0]['url']}>)"
            )
    return "\n".join(lines) + "\n"
