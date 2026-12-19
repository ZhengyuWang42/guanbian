"""Export the existing React UI with frozen, read-only API responses; no database writes."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

from juya.activity import activity_diff, build_activity, combine_selections
from juya.api import create_app, time_context
from juya.atlas_delivery import recent_knowledge_updates
from juya.content_workspace import digest_object, read_object
from juya.history_preview import coverage_markdown, quality_markdown
from juya.model_history import catalogue_scope, history_maintenance, quality_audit
from juya.paths import data_root, report_root, require_archive
from juya.product_history import coverage as product_coverage
from juya.query import Context, connection, dataset_revision
from juya.source_index import RECENT_REPORTS, build_index, source_url
from juya.source_index import check_safe as check_safe
from juya.source_index import load_atlas as load_atlas
from juya.temporal import SHANGHAI

FORMAT_VERSION = "juya-ui-review-3"
LISTS = ("entities", "event-catalog", "events", "candidates", "servings", "identity-decisions", "conflicts")


def frozen_app(
    root: Path,
    exported_at: str,
    default_date: str,
    frontend: Path | None = None,
    *,
    reference_atlas: dict[str, Any] | None = None,
    on_demand: bool = False,
) -> FastAPI:
    app = create_app(root, frontend, reference_atlas=reference_atlas, on_demand=on_demand)

    def frozen_context(
        valid_at: str | None = None, knowledge_mode: str = "as_known", recorded_at: str | None = None
    ) -> Context:
        return Context(valid_at or default_date, knowledge_mode, recorded_at, exported_at)

    app.dependency_overrides[time_context] = frozen_context
    return app


def database_state(root: Path) -> dict[str, Any]:
    """Read-only integrity and byte identity, not a full raw-archive hash scan."""
    c = connection(root)
    try:
        if [r[0] for r in c.execute("PRAGMA integrity_check")] != ["ok"]:
            raise ValueError("Database integrity check failed; stop export")
        if list(c.execute("PRAGMA foreign_key_check")):
            raise ValueError("Database foreign key check failed; stop export")
        schema_version = c.execute("PRAGMA user_version").fetchone()[0]
        revision = dataset_revision(c)
        counts = {
            r[0]: c.execute('SELECT count(*) FROM "' + r[0].replace('"', '""') + '"').fetchone()[0]
            for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        }
    finally:
        c.close()
    hashes = {}
    for name in ("atlas.sqlite3", "atlas.sqlite3-wal"):
        path = root / name
        if path.exists():
            with path.open("rb") as stream:
                hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "schema_version": schema_version,
        "dataset_revision": revision,
        "table_counts": counts,
        "database_hashes": hashes,
    }


def source_index(atlas: dict[str, Any]) -> str:
    sections = {
        "历史里程碑": atlas["history"]["items"],
        "工程范式": atlas["engineering"]["observations"] + atlas["engineering"]["concepts"],
        "模型演化": atlas["models"]["items"],
        "产品演化": atlas["products"]["items"],
    }
    if atlas.get("activity"):
        sections["资讯动态"] = atlas["activity"]["items"]
        if previews := atlas["activity"].get("historical"):
            sections["2025 史料待审"] = previews
    if preview := atlas.get("history_preview"):
        sections["V2.2 模型与关联资料"] = preview["models"]["items"]
    if preview := atlas.get("product_history"):
        sections["V2.3 产品史料与报道"] = preview["items"]

    lines = ["# 观变 · 原始资料索引", "", "日期以节点标注为准。外部原始资料在联网时打开。"]
    for heading, nodes in sections.items():
        lines.extend(("", f"## {heading}", ""))
        for node in nodes:
            for entry in node.get("sources", []):
                url = entry["url"]
                if source_url(url) is None:
                    raise ValueError(f"Unsafe source URL in {heading}")
                title = entry.get("display_title") or atlas["history_titles"][url]
                title = title.replace("[", r"\[").replace("]", r"\]")
                lines.append(f"- {node['title']} · [{title}](<{url}>)")
    return "\n".join(lines) + "\n"


def collect_snapshot(
    root: Path,
    exported_at: str,
    default_date: str,
    activity_selection: dict[str, Any] | None = None,
    *,
    history_preview: bool = False,
    product_history: bool = False,
    knowledge_depth: bool = False,
    knowledge_coverage: bool = False,
    interactive_knowledge: bool = False,
    foundations_knowledge: bool = False,
    llm_core_knowledge: bool = False,
    engineering_knowledge: bool = False,
    global_models: bool = False,
    global_products: bool = False,
    integrated_knowledge: bool = False,
    product_ux: bool = False,
    product_quality: bool = False,
    knowledge_evolution: bool = False,
    knowledge_semantics: bool = False,
    history_technology_depth: bool = False,
    product_history_depth: bool = False,
    product_semantic_quality: bool = False,
    model_family_evolution: bool = False,
    model_semantic_quality: bool = False,
    knowledge_file: Path | None = None,
    curation_file: Path | None = None,
) -> dict[str, Any]:
    before = database_state(root)
    atlas = load_atlas(
        history_preview=history_preview,
        product_history=product_history,
        knowledge=product_history,
        knowledge_depth=knowledge_depth,
        knowledge_coverage=knowledge_coverage,
        interactive_knowledge=interactive_knowledge,
        foundations_knowledge=foundations_knowledge,
        llm_core_knowledge=llm_core_knowledge,
        engineering_knowledge=engineering_knowledge,
        global_models=global_models,
        global_products=global_products,
        integrated_knowledge=integrated_knowledge,
        product_ux=product_ux,
        product_quality=product_quality,
        knowledge_evolution=knowledge_evolution,
        knowledge_semantics=knowledge_semantics,
        history_technology_depth=history_technology_depth,
        product_history_depth=product_history_depth,
        product_semantic_quality=product_semantic_quality,
        model_family_evolution=model_family_evolution,
        model_semantic_quality=model_semantic_quality,
    )
    if curation_file is not None:
        manifest = read_object(curation_file)
        prefixes = {
            "knowledge": "knowledge",
            "history_preview": "history-preview",
            "product_history": "product-history",
            "presentation": "presentation",
        }
        edition = manifest.get("edition", "")
        if (
            manifest.get("format") != "juya-curated-atlas-1"
            or not edition.startswith("v210-")
            or not edition.removeprefix("v210-").isdigit()
            or set(manifest["assets"]) != prefixes.keys()
        ):
            raise ValueError("Unrecognized curated Atlas manifest")
        for key, prefix in prefixes.items():
            descriptor = manifest["assets"][key]
            name = f"{prefix}-{edition}"
            value = read_object(curation_file.with_name(name + ".json"))
            if value.get("edition") != name or descriptor != {
                "edition": name,
                "sha256": digest_object(value),
            }:
                raise ValueError(f"Incompatible curated Atlas asset: {name}")
            atlas[key] = value
    elif knowledge_file is not None:
        edited = read_object(knowledge_file)
        if edited.get("format") != "juya-knowledge-1" or edited.get("edition") != knowledge_file.stem:
            raise ValueError("Unrecognized explicit frozen knowledge edition")
        atlas["knowledge"] = edited
    if directions := atlas.get("knowledge", {}).get("history_directions"):
        atlas["history"] = {
            **atlas["history"],
            "directions": directions,
            "items": [
                {**row, "category": directions["assignments"].get(row["milestone_id"], row["category"])}
                for row in atlas["history"]["items"]
            ],
        }
        preview_engineering = atlas["history_preview"]["engineering"]
        atlas["engineering"] = {
            **atlas["engineering"],
            **{
                key: [*atlas["engineering"][key], *preview_engineering.get(key, [])]
                for key in ("concepts", "relations")
            },
        }
        atlas["home_updates"] = {"items": recent_knowledge_updates(atlas)}
    check_safe(atlas)
    with closing(connection(root)) as c:
        if activity_selection is not None:
            atlas["activity"] = build_activity(root, c, atlas, activity_selection)
        sources = build_index(root, c, atlas, frozen=True)
    check_safe(sources)
    contexts = [
        {"valid_at": day, "knowledge_mode": mode, "recorded_at": ""}
        for day in dict.fromkeys([default_date, "2026-04-25", "2026-02-18"])
        for mode in ("as_known", "retrospective")
    ]
    contexts.append(
        {"valid_at": "2026-04-25", "knowledge_mode": "retrospective", "recorded_at": "2026-11-10"}
    )
    responses: dict[str, Any] = {}
    with TestClient(frozen_app(root, exported_at, default_date)) as client:
        for ctx in contexts:
            key = "|".join(ctx.values())
            params = {k: v for k, v in ctx.items() if v}

            def get(
                resource: str, extra: dict[str, Any] | None = None, params: dict[str, str] = params
            ) -> Any:
                response = client.get("/api/v1/" + resource, params={**params, **(extra or {})})
                if response.status_code != 200:
                    raise ValueError(f"API export failed: {resource}, HTTP {response.status_code}")
                result = response.json()
                check_safe(result)
                if result.get("dataset_revision", before["dataset_revision"]) != before["dataset_revision"]:
                    raise ValueError("Ledger changed during export; discard this run")
                return result

            data = {name: get(name) for name in ("meta", "organization-coverage")}
            for name in LISTS:
                result = get(name, {"limit": 100})
                while len(result["items"]) < result["total"]:
                    chunk = get(name, {"limit": 100, "offset": len(result["items"])})
                    if not chunk["items"] or chunk["total"] != result["total"]:
                        raise ValueError("Pagination changed or stopped")
                    result["items"].extend(chunk["items"])
                data[name] = result
            for row in data["entities"]["items"]:
                data["relations/" + row["id"]] = get("relations", {"entity_id": row["id"]})
            for resource, inventory in (("events", "event-catalog"), ("candidates", "candidates")):
                for row in data[inventory]["items"]:
                    data[resource + "/" + row["id"]] = get(resource + "/" + row["id"])
            responses[key] = data
            print(f"Snapshot {key}: {data['events']['total']} historical events", flush=True)
    if database_state(root) != before:
        raise ValueError("Database changed during export; no deliverable published")
    return {
        "format_version": FORMAT_VERSION,
        "exported_at": exported_at,
        "default_date": default_date,
        "dataset_revision": before["dataset_revision"],
        "validation": {
            "sqlite_integrity_check": "ok",
            "foreign_key_violations": 0,
            "database_and_wal_bytes_unchanged": True,
            "schema_version": before["schema_version"],
            "table_counts_unchanged": before["table_counts"],
            "evidence_scope": "API-referenced evidence and decisions only; not a full raw archive scan",
        },
        "contexts": contexts,
        "responses": responses,
        "atlas": atlas,
        "sources": sources,
    }


def embed_html(dist: Path, snapshot: dict[str, Any]) -> str:
    html = (dist / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script\b[^>]*src="([^"]+)"[^>]*></script>', html)
    styles = re.findall(r'<link\b[^>]*href="([^"]+\.css)"[^>]*>', html)
    if len(scripts) != 1 or len(styles) != 1:
        raise ValueError("Expected a single Vite script and stylesheet; inspect build before exporting")

    def asset(url: str) -> str:
        path = (dist / url.lstrip("/")).resolve()
        if not path.is_relative_to(dist.resolve()):
            raise ValueError("Asset escapes frontend build directory")
        return path.read_text(encoding="utf-8")

    js, css = asset(scripts[0]), asset(styles[0])
    if len(list((dist / "assets").iterdir())) != 2 or re.search(r"@import|url\(\s*['\"]?(?!data:)", css):
        raise ValueError("External or split assets require explicit bundling support")
    if "atlas" in snapshot:
        from juya.atlas_delivery import recent_nodes

        snapshot = {**snapshot, "atlas": {**snapshot["atlas"], "home_nodes": recent_nodes(snapshot["atlas"])}}
    data = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    js = re.sub(r"</script", r"<\\/script", js, flags=re.IGNORECASE)
    html = re.sub(r'<script\b[^>]*src="[^"]+"[^>]*></script>', "", html)
    html = re.sub(r'<link\b[^>]*href="[^"]+\.css"[^>]*>', lambda _: f"<style>{css}</style>", html)
    without_favicon = re.sub(
        r'<link rel="icon" type="image/svg\+xml" href="data:image/svg\+xml,[^"<>\r\n]+"/>',
        "",
        html,
        count=1,
    )
    if re.search(r"<(?:script|link|img)\b[^>]*(?:src|href)=", without_favicon):
        raise ValueError("Unbundled resource in HTML")
    policy = (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    html = html.replace("<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{policy}">')
    return html.replace(
        "</body>",
        f'<script id="juya-review-data" type="application/json">{data}</script>\n'
        f'<script type="module">{js}</script></body>',
    )


def bundle_curation_review(
    out: Path, baseline: Path, draft_path: Path, snapshot: dict[str, Any], entries: list[str]
) -> list[str]:
    """Package the exact pending draft and its provenance without exposing source bodies."""
    names = ["formal-curation-review.md", "formal-review.json", "formal-curation-draft.json"]
    packet_path = baseline / names[1]
    packet_bytes, draft_bytes = packet_path.read_bytes(), draft_path.read_bytes()
    packet, draft = json.loads(packet_bytes), json.loads(draft_bytes)
    check_safe(packet)
    check_safe(draft)
    if (
        packet.get("format") != "juya-v21c-operator-review-1"
        or packet.get("dataset_revision") != snapshot["dataset_revision"]
        or packet.get("existing_draft_sha256") != digest_object(draft)
        or draft.get("reviews") != {}
    ):
        raise ValueError("Pending curation packet does not match the snapshot and exact draft")
    for item in packet["pending_exact_records"]:
        collection, field, identifier = item["path"].split("/")
        fields = draft[collection][field]
        if (
            item.get("review_status") != "pending_exact_record_review"
            or item["record_sha256"] != digest_object(item["node"])
            or not any(row["id"] == identifier and row == item["node"] for row in fields)
        ):
            raise ValueError("Pending curation record differs from the exact draft")

    markdown = (baseline / names[0]).read_text(encoding="utf-8")
    markdown = re.sub(r"\[[^\]\n]+\]\(juya-ui-review\.zip\)", "[审阅说明](README.md)", markdown)
    markdown, replaced = re.subn(
        r"\]\((?:[^()\n]+/)?formal-curation-draft\.json\)", f"]({names[2]})", markdown
    )
    if replaced != 1:
        raise ValueError("Expected one draft reference in the curation review")
    for target in re.findall(r"\]\(<?([^>\n)]+)>?\)", markdown):
        parsed = urlsplit(target)
        if not parsed.scheme and not parsed.netloc and unquote(parsed.path) in entries + names:
            continue
        if parsed.scheme not in {"http", "https"} or not source_url(target):
            raise ValueError(f"Curation review link is outside the bundle: {target}")
    check_safe(markdown)
    (out / names[0]).write_text(markdown, encoding="utf-8")
    (out / names[1]).write_bytes(packet_bytes)
    (out / names[2]).write_bytes(draft_bytes)
    return names


def main() -> None:
    parser = argparse.ArgumentParser(description="export-ui-review: build, snapshot, browser-check and ZIP")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--activity", type=Path, action="append", help="Include activity selections, earliest batch first"
    )
    parser.add_argument(
        "--from-review", type=Path, help="Reuse an activity snapshot and compare to its offline HTML"
    )
    parser.add_argument(
        "--curation-draft", type=Path, help="Bundle the exact pending draft associated with --from-review"
    )
    parser.add_argument(
        "--refresh-readability",
        action="store_true",
        help="Check model, product and recent timelines against --from-review and capture updated views",
    )
    parser.add_argument(
        "--history-preview", action="store_true", help="Include V2.2 pending history and its coverage"
    )
    parser.add_argument(
        "--product-history", action="store_true", help="Include V2.3 product history and verify"
    )
    parser.add_argument(
        "--knowledge-depth", action="store_true", help="Export and verify V2.4 knowledge depth"
    )
    parser.add_argument("--knowledge-coverage", action="store_true", help="Export the V2.5 knowledge edition")
    parser.add_argument(
        "--daily-increment", type=Path, help="Validated main-archive increment report for V2.3"
    )
    parser.add_argument(
        "--history-baseline",
        type=Path,
        help="Include exact catalogue scope reconciliation for a reviewed V2.2 export",
    )
    parser.add_argument("--serve-reference", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--atlas-on-demand", action="store_true", help="Serve versioned Atlas data on demand")
    parser.add_argument("--frontend-dist", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=18765, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.knowledge_depth = args.knowledge_depth or args.knowledge_coverage
    args.product_history = args.product_history or args.knowledge_depth
    if args.from_review and (args.activity or args.history_preview or args.product_history):
        parser.error("Use --from-review with an optional --curation-draft, or use --activity")
    if args.curation_draft and not (args.from_review or args.history_preview):
        parser.error("--curation-draft requires --from-review or --history-preview")
    if args.refresh_readability and not args.from_review:
        parser.error("--refresh-readability requires --from-review")
    if args.history_baseline and not args.history_preview:
        parser.error("--history-baseline requires --history-preview")
    if args.daily_increment and not args.product_history:
        parser.error("--daily-increment requires --product-history")
    repo = Path(__file__).resolve().parents[2]
    if not args.serve_reference:
        os.chdir(repo)
    args.data_dir = data_root(args.data_dir).resolve()
    require_archive(args.data_dir)
    if args.serve_reference:
        import uvicorn

        frozen = json.loads(args.serve_reference.read_text(encoding="utf-8"))
        if frozen.get("format_version") != FORMAT_VERSION or database_state(args.data_dir)[
            "dataset_revision"
        ] != frozen.get("dataset_revision"):
            raise ValueError("Select a compatible review snapshot for the selected archive revision")
        frontend = (args.frontend_dist or repo / "frontend/dist").resolve()
        if not frontend.is_relative_to(repo) or not (frontend / "index.html").is_file():
            raise ValueError("Select a built frontend directory inside the workspace")
        app = frozen_app(
            args.data_dir,
            frozen["exported_at"],
            frozen["default_date"],
            frontend,
            reference_atlas=frozen["atlas"],
            on_demand=args.atlas_on_demand,
        )
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return
    started = datetime.now(SHANGHAI)
    reports = report_root().resolve()
    output = (args.output_dir or reports / "m2-ui-review").resolve()
    out = output / (started.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    if not out.is_relative_to(reports):
        raise ValueError("UI review exports must stay under the selected local report root")
    subprocess.run(
        ["npm.cmd" if os.name == "nt" else "npm", "--prefix", "frontend", "run", "build"], check=True
    )
    if args.from_review:
        snapshot = read_object(args.from_review / "snapshot.json")
        if snapshot.get("format_version") != FORMAT_VERSION or not snapshot.get("atlas", {}).get("activity"):
            raise ValueError("Expected a frozen activity review snapshot in the current format")
        check_safe(snapshot)
    else:
        selection = (
            combine_selections([read_object(path) for path in args.activity]) if args.activity else None
        )
        snapshot = collect_snapshot(
            args.data_dir,
            started.isoformat(),
            started.date().isoformat(),
            selection,
            history_preview=args.history_preview or args.product_history,
            product_history=args.product_history,
            knowledge_depth=args.knowledge_depth,
            knowledge_coverage=args.knowledge_coverage,
        )
    activity = snapshot["atlas"].get("activity")
    preview = snapshot["atlas"].get("history_preview")
    scope_report = None
    maintenance = None
    if (args.history_preview or args.product_history) and preview and preview.get("model_knowledge"):
        reviewed = read_object(args.history_baseline / "snapshot.json") if args.history_baseline else None
        scope_report = {"final": catalogue_scope(snapshot)}
        if reviewed:
            reviewed_scope = catalogue_scope(reviewed)
            for filename, side in (("verification-live.json", "live"), ("verification.json", "offline")):
                verification = read_object(args.history_baseline / filename)
                counts = next(
                    check
                    for check in verification["checked"]
                    if isinstance(check, dict) and "versionCount" in check
                )
                if (
                    not verification["passed"]
                    or verification["edition"] != reviewed_scope["history_edition"]
                    or verification["dataset_revision"] != reviewed_scope["dataset_revision"]
                    or counts["versionCount"] != reviewed_scope["levels"]["versions"][side + "_count"]
                    or counts["materials"] != reviewed_scope["levels"]["materials"][side + "_count"]
                ):
                    raise ValueError(
                        f"Reviewed catalogue projection differs from browser evidence: {filename}"
                    )
            scope_report["reviewed"] = reviewed_scope
        maintenance = history_maintenance(snapshot, reviewed)
    html = embed_html(repo / "frontend/dist", snapshot)
    out.mkdir(parents=True, exist_ok=False)
    (out / "juya-interactive-review.html").write_text(html, encoding="utf-8")
    # This local verification input is deliberately excluded from the upload ZIP.
    (out / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    if scope_report:
        (out / "catalog-scope-diff.json").write_text(
            json.dumps(scope_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    verifier = (
        ["frontend/scripts/verify-activity.mjs", str(out)]
        if activity
        else ["frontend/scripts/verify-review.mjs", str(out), sys.executable, str(args.data_dir.resolve())]
    )
    if not args.refresh_readability:
        if args.history_preview:
            verifier = ["frontend/scripts/verify-history-preview.mjs", str(out)]
        if args.product_history:
            verifier = ["frontend/scripts/verify-product-history.mjs", str(out)]
        if args.knowledge_depth:
            verifier = ["frontend/scripts/verify-knowledge-depth.mjs", str(out)]
        subprocess.run(["node", *verifier], check=True)
        if args.history_preview or args.product_history:
            before = database_state(args.data_dir)
            subprocess.run(
                ["node", *verifier, "--live", sys.executable, str(args.data_dir.resolve())], check=True
            )
            if database_state(args.data_dir) != before:
                raise ValueError("Database changed during the loopback comparison")
    scope = (
        f"资讯动态收录 {len(activity['items'])} 条。日期按日报期日显示。"
        f"本批 {len(activity['batch_report_ids'])} 条结构化日报条目及其引用可在信息源检索查阅。"
        if activity
        else f"最近收录最多 {RECENT_REPORTS} 条已解析日报条目和引用链接。"
    )
    if activity and activity.get("historical"):
        scope += f"\n另有 {len(activity['historical'])} 条 2025 史料待审节点，沿用登记出处及日期角色。"
    phase = "V2.1-D" if args.from_review else "V2.1-C" if activity else "V2.1-A"
    if args.history_preview:
        phase = "V2.2"
    if args.product_history:
        phase = "V2.3"
    if args.knowledge_depth:
        phase = "V2.5" if args.knowledge_coverage else "V2.4"
    history_start = 1936 if args.knowledge_coverage else 1943 if args.product_history else 1950
    readme = f"""# 观变 · {phase} 离线审阅

双击 juya-interactive-review.html，在 Chrome / Edge 中打开，无需安装或启动服务。
首页包含 {history_start}—2026 六阶段历史长轴、技术范式图与近期变化。
模型与产品页可按公司、类型和场景筛选，拖动时间轴滑块并点击节点查看中文详情。
窄屏使用可操作的时间线列表。页面截图和中文原始资料索引随 ZIP 提供。
六项导航包含「信息源检索」。总览与研究工具可进入机构、数据观察及历史事件。
本次导出收录 {len(snapshot["sources"]["items"])} 条资料，含已登记的策展资料、事件相关的日报与证据。
{scope}
资料索引版本 {snapshot["sources"]["index_revision"][:12]}。
17 个历史节点与新的工程、模型、产品策展采用独立版本。事实账本继续使用下列冻结历史上下文。
导出时间：{snapshot["exported_at"]}；数据版本：{snapshot["dataset_revision"]}。
当前状态仍为 M2 ENGINEERING COMPLETE / DATA GATE PENDING。

保留现有 React 页面：导航、机构/模型详情、事件/短证据摘录、修订折叠、
verified/reported/机构/类型过滤、快照文本搜索、分页、审核候选、返回与窄屏导航。
历史上下文下拉框含 {len(snapshot["contexts"])} 组真实 Python API 结果；日期控件可输入其他日期，
但未导出的组合只显示明确提示，不显示推测结果。recorded_at 仅支持已列组合。
当前目录和完整修订审计包含后来资料，仍按正式版标记为非历史结论。

历史事件的来源与证据资格组合筛选需要本地完整版。离线信息源可按关键词、来源、资料类型和日期角色查阅冻结条目。
外部原始来源链接需要联网。离线阅读范围为已导出的元数据和短摘录。
截图来自实际离线 React 看板，字体使用设备已有字体，跨设备可能略有差异。

提交给 ChatGPT：上传 ZIP，或上传 HTML 与两张 PNG；说明要改的页面、
历史上下文、控件和预期效果。聊天预览器可能不执行 JavaScript，需下载后在浏览器打开。
此快照供界面讨论，不是实时数据，也不代表 verified 事实覆盖已完成。
"""
    if args.from_review:
        readme += (
            "\n## 阅读与画面对照\n\n"
            "图表默认使用智能标签。可以切换全部标签或仅节点，密集组可点击展开原记录。"
            "需要逐条查阅时使用日期列表。模型家族和产品类别保留独立筛选。\n"
        )
        if args.refresh_readability:
            readme += (
                "收尾截图沿用已审阅的冻结内容。[七机构模型](seven-models.png) · "
                "[DeepSeek 核心模型](deepseek-full.png) · [编程开发](coding-products.png) · "
                "[近期资讯](recent.png)。\n"
            )
        else:
            readme += "打开 [八组画面对照](comparison/index.html) 检查同一冻结内容的改前及改后。\n"
    if args.history_preview:
        readme += (
            "\n## 模型历史与出处\n\n"
            "模型演化支持完整历史、近年、自定义日期以及模型目录。点选节点打开浮动详情，"
            "手机端在底部展开。原始资料链接可直接打开对应网页。"
            "时间轴默认显示代际演化，完整版本补充具体模型和变体，全部资料同时提供权重分发、服务与关联资料。"
            "[覆盖表与原始资料](MODEL-COVERAGE.md) 列明日期和参数口径、起止范围与待核条目。\n"
            "\n[目录数据](history-preview-v22.json) · [原 338 个标识对账](catalog-reconciliation.json) · "
            "[结构化整改清单](model-quality-audit.json) · [本地正式版验收](verification-live.json) · "
            "[断网验收](verification.json)\n"
            "\n[七机构总览](v22-models-all.png) · [OpenAI](v22-models-openai.png) · "
            "[Anthropic](v22-models-anthropic.png) · [Google](v22-models-google.png) · "
            "[DeepSeek](v22-models-deepseek.png) · [Alibaba](v22-models-alibaba.png) · "
            "[智谱](v22-models-zhipu.png) · [Kimi](v22-models-kimi.png)\n"
            "\n[模型目录](v22-model-catalog.png) · [桌面详情](v22-floating-detail.png) · "
            "[移动详情](v22-mobile-detail.png) · [产品](v22-products.png) · "
            "[技术范式](v22-paradigms.png) · [本批日报](v22-recent-detail.png)\n"
        )
        if scope_report and maintenance:
            version_scope = scope_report["final"]["levels"]["versions"]
            material_scope = scope_report["final"]["levels"]["materials"]
            readme += (
                f"\n本地正式版含 {version_scope['live_count']} 个型号与变体、"
                f"{material_scope['live_count']} 条全部资料。"
                f"离线版含 {version_scope['offline_count']} 个型号与变体、"
                f"{material_scope['offline_count']} 条全部资料。导出选入的额外活动节点及数据口径可逐条检查。"
                "\n\n[正式与离线 ID 对账](catalog-scope-diff.json) · "
                "[历史维护清单](history-maintenance.json)\n"
            )
    if args.knowledge_depth:
        readme += (
            "\n## 研究正文\n\n"
            "技术范式的知识目录可按深度和中英文别名查阅。"
            "深度正文提供章节目录、术语对照、出处、教学图解和前置阅读。\n\n"
            "[知识覆盖](KNOWLEDGE-COVERAGE.md) · [来源与署名](EXTERNAL-KNOWLEDGE-SOURCES.md) · "
            f"[知识与图解 JSON](knowledge-v{25 if args.knowledge_coverage else 24}.json) · "
            + (
                "[覆盖与维护说明](V2.5-KNOWLEDGE-COVERAGE-ACCEPTANCE.md) · "
                if args.knowledge_coverage
                else "[编译输入与维护说明](V2.4-KNOWLEDGE-DEPTH-ACCEPTANCE.md) · "
            )
            + "[正式版验证](verification-live.json) · [离线版验证](verification.json)\n"
        )
    elif args.product_history:
        readme += (
            "\n## 知识阅读\n\n"
            "从总览进入研究专题，或在历史、技术、模型和产品详情选择「阅读完整知识」。"
            "技术范式的知识目录支持中文与英文术语检索。正文包含出处、研究关系和适用边界。\n\n"
            "[知识覆盖](KNOWLEDGE-COVERAGE.md) · [外部来源与署名](EXTERNAL-KNOWLEDGE-SOURCES.md) · "
            "[可重建来源](knowledge-source-observations-v23.json) · [知识与关系 JSON](knowledge-v23.json)\n"
            "\n## 产品演化\n\n"
            "在产品演化、完整功能及全部资料之间切换。通过产品目录进入具体产品，"
            "用机构、场景、家族和时间筛选查看原始公告、更新日志、渠道及观察。"
            "待审史料和日报观察的身份见节点详情。V2.3 产品资料使用同一产品版次，"
            "此离线包另载入命令指定的既有冻结活动。\n\n"
            "[七机构覆盖清单](PRODUCT-COVERAGE.md) · [产品史料 JSON](product-history-v23.json) · "
            "[覆盖与关系 JSON](product-coverage.json) · [正式版验证](verification-live.json) · "
            "[离线验证](verification.json)\n\n"
            "[全历史](v23-products-all.png) · [产品目录](v23-product-catalog.png) · "
            "[桌面详情](v23-desktop-detail.png) · [移动抽屉](v23-mobile-detail.png)\n"
        )
        if args.daily_increment:
            readme += "\n[本轮日报增量](product-daily-increment.json)\n"
    if args.curation_draft:
        readme += (
            "\n## 候审文件\n\n"
            "先完整解压 ZIP，再打开 [集中候审](formal-curation-review.md)。"
            "精确记录和证据引用见 [候审 JSON](formal-review.json)，"
            "对应 [待审草稿](formal-curation-draft.json) 保留原摘要。"
            "逐条策展审核由独立流程处理，原始文档按候审页所列出处查阅。\n"
        )
    (out / "README.md").write_text(readme, encoding="utf-8")
    (out / "SOURCES.zh-CN.md").write_text(source_index(snapshot["atlas"]), encoding="utf-8")
    screenshots = ["seven-models.png", "deepseek-full.png", "coding-products.png", "recent.png"]
    if args.knowledge_depth:
        screenshots = sorted(
            path.name for path in out.glob(f"v{25 if args.knowledge_coverage else 24}-*.png")
        )
    elif args.product_history:
        screenshots = sorted(path.name for path in out.glob("v23-*.png"))
    elif args.history_preview:
        screenshots = sorted(path.name for path in out.glob("v22-*.png"))
    elif not args.refresh_readability:
        screenshots = [
            "juya-review-desktop.png",
            "juya-review-mobile.png",
            "juya-review-paradigms.png",
            "juya-review-models.png",
            "juya-review-products.png",
            "juya-review-sources-desktop.png",
            "juya-review-sources-mobile.png",
        ]
    names = [
        "juya-interactive-review.html",
        *screenshots,
        "SOURCES.zh-CN.md",
        "README.md",
        "verification.json",
    ]
    if activity:
        (out / "activity-content-diff.md").write_text(activity_diff(activity), encoding="utf-8")
        names.append("activity-content-diff.md")
        if activity.get("historical") and not (
            args.refresh_readability or args.history_preview or args.product_history
        ):
            names.append("juya-review-history-preview.png")
    if args.from_review:
        command = [
            "node",
            "frontend/scripts/verify-readability.mjs",
            str(args.from_review.resolve() / "juya-interactive-review.html"),
            str(out),
        ]
        if args.refresh_readability:
            command.append("--refresh")
        subprocess.run(command, check=True)
        if not args.refresh_readability:
            names.extend(path.relative_to(out).as_posix() for path in sorted((out / "comparison").iterdir()))
    if args.history_preview or args.product_history:
        filename = "MODEL-COVERAGE.md"
        preview = snapshot["atlas"]["history_preview"]
        if preview.get("model_knowledge"):
            baseline = read_object(repo / "seeds/history-preview-v22.json")
            quality = quality_audit(baseline, preview, snapshot["atlas"]["models"]["items"], activity)
            (out / filename).write_text(
                quality_markdown(preview, baseline, snapshot["atlas"]), encoding="utf-8"
            )
            for name, content in [
                ("history-preview-v22.json", preview),
                ("catalog-reconciliation.json", preview["catalog_reconciliation"]),
                ("model-quality-audit.json", quality),
            ]:
                (out / name).write_text(
                    json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                names.append(name)
            if scope_report and maintenance:
                (out / "history-maintenance.json").write_text(
                    json.dumps(maintenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                names.extend(["catalog-scope-diff.json", "history-maintenance.json"])
        else:
            (out / filename).write_text(coverage_markdown(preview), encoding="utf-8")
        names.extend([filename, "verification-live.json"])
    if args.product_history:
        product = snapshot["atlas"]["product_history"]
        knowledge = snapshot["atlas"]["knowledge"]
        metrics, markdown = product_coverage(product)
        (out / "PRODUCT-COVERAGE.md").write_text(markdown, encoding="utf-8")
        names.extend(["PRODUCT-COVERAGE.md", "verification-live.json"])
        exports = {
            "product-history-v23.json": product,
            "product-coverage.json": metrics,
            (
                "knowledge-v25.json"
                if args.knowledge_coverage
                else "knowledge-v24.json"
                if args.knowledge_depth
                else "knowledge-v23.json"
            ): knowledge,
        }
        original_milestones = {row["milestone_id"] for row in snapshot["atlas"]["history"]["items"]}
        heading = {
            "history": "历史里程碑",
            "technology": "技术目录",
            "model": "模型研究",
            "product": "产品研究",
        }
        coverage = [
            f"# JUYA {phase} 知识覆盖",
            "",
            f"审阅版次 {knowledge['edition']}。正文与字段观察处于研究待审层。",
        ]
        for kind, title in heading.items():
            coverage.extend(("", f"## {title}", ""))
            for article in knowledge["articles"]:
                if article["kind"] != kind:
                    continue
                classification = (
                    (" · 既有节点深化" if article["target"] in original_milestones else " · 新增研究节点")
                    if kind == "history"
                    else ""
                )
                level = article.get("depth", {}).get("level", "L1")
                chapters = "、".join(
                    chapter["title"] for chapter in article.get("depth", {}).get("chapters", [])
                )
                coverage.append(
                    (
                        f"- [{article['title']}](juya-interactive-review.html#/knowledge/{article['id']})"
                        if args.knowledge_coverage
                        else f"- {article['title']}"
                    )
                    + f" · {article['domain']}{classification} · "
                    f"{len(article['sources'])} 个引文入口 · {len(article['relations'])} 条具名关系"
                    + (f" · {level}。{chapters}" if args.knowledge_depth else "")
                )
        coverage.extend(("", "## 外部来源与已纳入条目", ""))
        for key, source in knowledge["external"].items():
            rows = [article for article in knowledge["articles"] if key in article["external"]]
            linked = "、".join(
                f"[{article['title']}](juya-interactive-review.html#/knowledge/{article['id']})"
                for article in rows
            )
            coverage.append(f"- {source['display_title']} · {len(rows)} 篇。{linked}")
        (out / "KNOWLEDGE-COVERAGE.md").write_text("\n".join(coverage) + "\n", encoding="utf-8")
        names.append("KNOWLEDGE-COVERAGE.md")
        for source in [
            repo / "docs/EXTERNAL-KNOWLEDGE-SOURCES.md",
            *sorted((repo / "seeds").glob("knowledge-*-v23.tsv")),
            repo / "seeds/knowledge-source-observations-v23.json",
        ]:
            (out / source.name).write_bytes(source.read_bytes())
            names.append(source.name)
        if args.knowledge_depth:
            from shutil import copyfile

            if args.knowledge_coverage:
                content = repo / "seeds/knowledge-coverage-v25"
                additions = [
                    repo / "seeds/knowledge-source-targets-v25.tsv",
                    repo / "seeds/knowledge-source-observations-v25.json",
                    repo / "docs/V2.5-KNOWLEDGE-COVERAGE-ACCEPTANCE.md",
                    repo / "scripts/rebuild-knowledge-v25.py",
                    repo / "scripts/reconcile-knowledge-v25.py",
                    repo / "scripts/rebuild-knowledge-v24.py",
                    repo / "seeds/knowledge-v24.json",
                ]
                diff_report, diff_summary = "EXTERNAL-KNOWLEDGE-DIFF.json", "EXTERNAL-KNOWLEDGE-DIFF.md"
                subprocess.run(
                    [
                        sys.executable,
                        "-X",
                        "utf8",
                        "scripts/reconcile-knowledge-v25.py",
                        "--data-dir",
                        str(args.data_dir.resolve()),
                        "--output",
                        str(out / diff_report),
                        "--markdown",
                        str(out / diff_summary),
                    ],
                    check=True,
                )
                names.extend([diff_report, diff_summary])
            else:
                content = repo / "seeds/knowledge-depth-v24"
                additions = [
                    repo / "seeds/knowledge-source-targets-v24.tsv",
                    repo / "seeds/knowledge-source-observations-v24.json",
                    repo / "docs/V2.4-KNOWLEDGE-DEPTH-ACCEPTANCE.md",
                ]
            for source in [
                *sorted(content.iterdir()),
                *additions,
            ]:
                name = f"{content.name}/{source.name}" if source.parent == content else source.name
                destination = out / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, destination)
                names.append(name)
        if args.daily_increment:
            daily = read_object(args.daily_increment)
            if daily["status"] != "completed":
                raise ValueError("Expected a completed validated daily append")
            exports["product-daily-increment.json"] = {
                key: daily[key]
                for key in (
                    "run_id",
                    "mode",
                    "source_run_started_at",
                    "source_run_finished_at",
                    "upstream_requests_during_apply",
                    "delta",
                    "parsed",
                    "old_rows",
                )
            }
        for name, content in exports.items():
            check_safe(content)
            (out / name).write_text(
                json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            names.append(name)
    if args.curation_draft:
        pending_from = args.from_review or args.curation_draft.parent
        names.extend(bundle_curation_review(out, pending_from, args.curation_draft, snapshot, names))
    names = list(dict.fromkeys(names))
    with zipfile.ZipFile(out / "juya-ui-review.zip", "x", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(out / name, name)
    with zipfile.ZipFile(out / "juya-ui-review.zip") as z:
        if z.testzip() is not None or sorted(z.namelist()) != sorted(names):
            raise ValueError("ZIP verification failed")
    print(
        json.dumps(
            {"files": {str(out / n): (out / n).stat().st_size for n in [*names, "juya-ui-review.zip"]}},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
