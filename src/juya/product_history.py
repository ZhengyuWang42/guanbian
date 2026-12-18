"""Compile publisher product history and separately identified local report observations."""

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime
from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from juya.parse_integrity import content_errors
from juya.paths import report_root
from juya.query import connection
from juya.remote_content import archived_label, legacy_fork_url
from juya.source_index import check_safe, report_id, source_url

Record = dict[str, Any]
SEEDS = Path("seeds")
EDITION = "product-history-v23-20261130"
AS_OF = "2026-11-30"
ORGS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google": "Google",
    "deepseek": "DeepSeek",
    "alibaba": "Alibaba",
    "zhipu": "智谱",
    "kimi": "月之暗面 Moonshot AI",
}
CATEGORIES = {
    "assistant": "消费者助手与应用",
    "coding": "编程开发",
    "research": "研究与搜索",
    "creative": "图像与视频创作",
    "browser": "浏览器与计算机操作",
    "agents": "智能体与自动化",
    "enterprise": "企业应用与工作流",
    "developer": "开发者平台",
    "other": "相关产品资讯",
}
FAMILIES = {
    "chatgpt": "ChatGPT 与浏览器",
    "openai-platform": "OpenAI 开发平台",
    "openai-coding": "OpenAI 编程工具",
    "openai-creative": "OpenAI 创作工具",
    "claude-assistant": "Claude 助手",
    "claude-platform": "Claude 开发平台",
    "claude-coding": "Claude 编程工具",
    "claude-work": "Claude 工作应用",
    "google-assistants": "Google 对话助手",
    "google-search": "Google 搜索",
    "google-research": "Google 研究与自动化",
    "google-work": "Google 协作套件",
    "google-cloud": "Google 开发与云平台",
    "google-coding": "Google 编程工具",
    "google-creative": "Google 创作工具",
    "deepseek-assistant": "DeepSeek 助手",
    "deepseek-platform": "DeepSeek 开发平台",
    "qwen-assistant": "千问助手",
    "alibaba-platform": "阿里云开发平台",
    "qwen-coding": "阿里编程与代理工具",
    "glm-assistant": "智谱助手",
    "glm-platform": "智谱开发平台",
    "glm-agents": "智谱代理与编程工具",
    "kimi-assistant": "Kimi 助手",
    "kimi-platform": "Kimi 开发平台",
    "kimi-coding": "Kimi 编程工具",
    "kimi-work": "Kimi 工作应用",
}
ROLES = {
    "product": "产品入口",
    "preview": "公开预览",
    "launch": "正式发布",
    "feature": "功能变化",
    "model": "模型接入",
    "channel": "渠道扩展",
    "service": "服务变化",
    "plan": "计划与适用范围",
    "rename": "更名",
    "migration": "迁移",
    "retirement": "退役",
    "observation": "官方资料观察",
    "log": "官方更新记录",
    "report": "日报报道日期",
    "legacy": "既有史料",
}
STATE = {
    "sora": "网页、应用和 API 已退役",
    "operator": "并入 ChatGPT agent",
    "kimi-cli": "旧仓库已归档",
    "codex-2021": "早期接口",
}
PRODUCT_RELATIONS = {
    ("operator", "migration"): ("chatgpt", "agent", "并入的产品能力"),
    ("google-assistant", "migration"): ("gemini-app", "", "移动端迁移到的产品"),
    ("claude-design", "handoff"): ("claude-code", "", "交付到的编程工具"),
    ("kimi-cli", "archive"): ("kimi-code", "", "官方指定的新版入口"),
}
GAPS = {
    "OpenAI": "早期插件、各地移动发布、旧 Codex API 退役、企业和教育租户的历史差异。",
    "Anthropic": "早期合作方访问日、桌面渠道、部分企业产品和区域可用性仍需逐条对账。",
    "Google": "早期 Google Assistant、Labs 试验停运与企业服务名称迁移分批补核，逐地区投放继续核对。",
    "DeepSeek": "最早网页和移动商店各版本、限量试验与阶段性 API 端点仍需按一手档案核对。",
    "Alibaba": "千问国内产品与全球工作台的早期关系、地域规则、百炼前身和阿里合作产品持续核查。",
    "智谱": "智谱清言和开放平台的早期发布、应用商店历史及国内外渠道迁移日期待补。",
    "月之暗面 Moonshot AI": "最早 Kimi 网页、旧 CLI 首发与停止维护、地区渠道和 Office 初始公开日期待补。",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_bytes())


def tsv(name: str, width: int) -> list[list[str]]:
    path = SEEDS / f"product-{name}-v23.tsv"
    result = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        fields = [field.strip() for field in line.split("|")]
        if len(fields) != width:
            raise ValueError(f"{path.name}:{number} has {len(fields)} fields, expected {width}")
        result.append(fields)
    return result


def timing(day: str, role: str) -> Record | None:
    if not day:
        return None
    suffix = {4: "-01-01", 7: "-01", 10: ""}[len(day)]
    date.fromisoformat(day + suffix)
    if day > AS_OF:
        raise ValueError(f"Future product date: {day}")
    return {"value": day, "role": role, "precision": {4: "year", 7: "month", 10: "day"}[len(day)]}


def product_node(
    product: Record,
    node_id: str,
    title: str,
    time: Record | None,
    sources: list[Record],
    role: str,
    primary: bool,
    summary: str,
    **notes: Any,
) -> Record:
    return {
        "id": node_id,
        "track": product["track"],
        "organization": product["organization"],
        "kind": "Framework" if product["kind"] == "Framework" else "Product",
        "title": title,
        "english": product["name"],
        "time": time,
        "reference_edition": EDITION,
        "action": time["role"] if time else ROLES[role],
        "status": "史料待审",
        "summary": summary,
        "scenarios": [product["category"]],
        "sources": sources,
        "product": {"product_id": product["id"], "role": role, "primary": primary, **notes},
    }


class Headings(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tag = ""
        self.fragment = ""
        self.content: list[str] = []
        self.rows: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h1", "h2", "h3", "h4"}:
            self.tag = tag
            self.fragment = dict(attrs).get("id") or ""
            self.content = []

    def handle_endtag(self, tag: str) -> None:
        if tag == self.tag:
            self.rows.append(
                (tag, " ".join("".join(self.content).replace("\u200b", "").split()), self.fragment)
            )
            self.tag = ""

    def handle_data(self, data: str) -> None:
        if self.tag:
            self.content.append(data)


MONTH_DAY = re.compile(r"\b([A-Z][a-z]+ \d{1,2}, 20\d{2})\b")


def english_day(text: str) -> str:
    if match := MONTH_DAY.search(text):
        for pattern in ("%B %d, %Y", "%b %d, %Y"):
            try:
                return datetime.strptime(match[1], pattern).date().isoformat()
            except ValueError:
                pass
    return ""


def release_headings(key: str, raw: bytes) -> list[tuple[str, str, str]]:
    """Return the dated entry titles and upstream anchors actually present in a saved release log."""
    parsed = Headings()
    parsed.feed(raw.decode("utf-8"))
    rows = []
    day = ""
    for tag, title, fragment in parsed.rows:
        if title in {"Was this article helpful?", "Related Articles"}:
            break
        if key in {"oa-chat-notes", "oa-enterprise-notes"}:
            if tag == "h1":
                day = english_day(title)
            elif day and tag == "h2" and title:
                rows.append((day, title, fragment))
        elif tag == "h2" and key == "k-code-log" and (day := english_day(title)):
            rows.append((day, MONTH_DAY.sub("", title).strip(), fragment))
        elif tag == "h2" and key == "k-work-notes":
            if match := re.fullmatch(r"(\d+\.\d+\.\d+) \((20\d\d-\d\d-\d\d)\)", title):
                rows.append((match[2], match[1], fragment))
    return list(dict.fromkeys(row for row in rows if row[0] <= AS_OF and row[1]))


def log_topic(title: str) -> str:
    rules = (
        (r"retir|deprecat|sunset|discontinu", "退役与迁移"),
        (r"memory|personal|custom instruction|project|file", "个人化与资料管理"),
        (r"voice|audio|dictation|video|image|canvas", "创作与多模态"),
        (r"research|search|browse", "搜索与研究"),
        (r"api|connector|integrat|tool|mcp|agent", "工具、代理与平台"),
        (r"gpt-|gemini|claude|kimi|model", "模型与服务"),
        (r"admin|enterprise|edu|team|access|plan|region|countr", "组织部署与开放范围"),
        (r"ios|android|mac|windows|mobile|desktop", "移动与桌面渠道"),
    )
    return next((tag for pattern, tag in rules if re.search(pattern, title, re.I)), "界面与使用体验")


def normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold().replace("‑", "-").replace("–", "-")


_ORG_HINTS = {
    "openai": r"\bopenai\b|openai\.com",
    "anthropic": r"\banthropic\b|claude\.com",
    "google": r"\bgoogle\b|谷歌|deepmind|blog\.google",
    "deepseek": r"\bdeepseek\b",
    "alibaba": r"\balibaba\b|\bqwen\b|阿里|通义|千问|qoder",
    "zhipu": r"\bz\.ai\b|智谱|bigmodel\.cn|\bglm[- ]",
    "kimi": r"\bkimi\b|moonshot|月之暗面",
}


def report_nodes(root: Path, products: dict[str, Record]) -> tuple[list[Record], list[Record], Record]:
    matchers = []
    for product in products.values():
        for alias in {product["name"], *product["aliases"]}:
            key = normalized(alias)
            if len(key) < 3 or key in {
                "kimi",
                "z.ai",
                "operator",
                "stitch",
                "opal",
                "flow",
                "jules",
                "sora",
                "codex",
            }:
                continue
            pattern = re.escape(key)
            if key[0].isascii() and key[0].isalnum():
                pattern = r"(?<![a-z0-9])" + pattern
            if key[-1].isascii() and key[-1].isalnum():
                pattern += r"(?![a-z0-9])"
            matchers.append((len(alias), product["id"], re.compile(pattern)))
    matchers.sort(key=lambda entry: (-entry[0], entry[1], entry[2].pattern))
    word = {
        "chatgpt": r"\bchatgpt\b",
        "codex": r"\bcodex\b",
        "sora": r"\bsora\b",
        "gemini-app": r"\bgemini\b",
        "claude-app": r"\bclaude\b",
        "deepseek-app": r"\bdeepseek\b",
        "zai-chat": r"\bz\.ai\b",
        "kimi-app": r"\bkimi\b",
    }
    product_terms = re.compile(
        r"应用|客户端|网页|浏览器|插件|账号|账户|额度|计费|套餐|订阅|工作区|工具|平台|应用商店|"
        r"上线|开放|接入|切换|限免|定时|代理|发布|集成|停用|免费|检索|功能|macos|windows|android|\b(?:ios|api|cli)\b"
    )
    delivery_terms = re.compile(r"应用|客户端|网页|浏览器|订阅|额度|工作区|插件|商店|接入|服务|检索|\bapi\b")
    rows = []
    tracks: dict[str, Record] = {}
    stats: Counter[str] = Counter()
    affected: set[str] = set()
    with closing(connection(root)) as db:
        links: dict[tuple[str, str], list[str]] = defaultdict(list)
        for link in db.execute(
            "SELECT result_id,item_id,url,role FROM source_links "
            "WHERE role IN ('primary','related','inline') "
            "ORDER BY CASE role WHEN 'primary' THEN 0 WHEN 'related' THEN 1 ELSE 2 END,start_byte"
        ):
            if url := source_url(link["url"]):
                links[link["result_id"], link["item_id"]].append(url)
        for row in db.execute(
            "SELECT p.id AS parse_id,n.item_id,n.title,s.category,i.issue_date,v.url,v.sha256 "
            "FROM news_revisions n JOIN parsed_issues p ON p.id=n.result_id "
            "JOIN issues i ON i.id=p.issue_id JOIN versions v ON v.id=p.version_id "
            "JOIN parsed_sections s ON s.id=n.section_id "
            "WHERE p.status IN ('success','partial') AND i.issue_date<=? "
            "ORDER BY i.issue_date,n.item_id,p.id",
            (AS_OF,),
        ):
            stats["scanned_news_revisions"] += 1
            title = normalized(row["title"])
            category = row["category"]
            external = list(dict.fromkeys(links[row["parse_id"], row["item_id"]]))
            qualified = category in {"products", "developer_ecosystem"} or bool(product_terms.search(title))
            if not qualified or category in {"research_insights", "industry"}:
                continue
            if category == "model_releases" and not delivery_terms.search(title):
                continue
            identified = next((products[key] for _, key, rx in matchers if rx.search(title)), None)
            if "kimi for science" in title:
                identified = products["kimi-api"]
            if identified is None and (category == "products" or delivery_terms.search(title)):
                identified = next((products[key] for key, rx in word.items() if re.search(rx, title)), None)
            if identified is None and category == "products":
                hint = title + " " + " ".join(external[:2])
                marks = [org for org, rx in _ORG_HINTS.items() if re.search(rx, hint)]
                if len(marks) == 1:
                    org = marks[0]
                    track = "product-v23-reports-" + org
                    tracks[track] = {
                        "id": track,
                        "label": ORGS[org] + " · 产品归属待核",
                        "organization": ORGS[org],
                        "kind": "Product",
                        "category": CATEGORIES["other"],
                    }
                    identified = {
                        "id": "",
                        "name": ORGS[org],
                        "track": track,
                        "organization": ORGS[org],
                        "kind": "Product",
                        "category": CATEGORIES["other"],
                    }
                    stats["product_identity_pending"] += 1
            if identified is None:
                stats["other_or_unmapped"] += 1
                continue
            if not source_url(row["url"]):
                stats["missing_traceable_link"] += 1
                continue
            if not external:
                stats["report_archive_only"] += 1
            rid = report_id(row["parse_id"], row["item_id"])
            identifier = "report-v23-product-" + rid.removeprefix("report-")
            report_title = (
                archived_label(rid, row["issue_date"], identified["name"], category)
                if legacy_fork_url(row["url"])
                else row["title"]
            )
            original = [
                {"url": url, "display_title": "日报所列原始链接", "kind": "报道引用"} for url in external[:3]
            ]
            sources = [*original, {"url": row["url"], "display_title": report_title, "kind": "橘鸦日报"}]
            summary = {
                "rumors_outlook": "原栏目为前瞻与传闻，保留报道时间与原链接，产品状态继续核对。",
                "developer_ecosystem": "开发生态栏的产品及工具观察，发布范围按所引上游资料核对。",
            }.get(category, "日报记录的产品变化，具体适用范围及正式日期以发布方资料为准。")
            if not external:
                summary += "该归档条目未登记可直接打开的上游原文。"
            node = product_node(
                identified,
                identifier,
                report_title,
                timing(row["issue_date"], "日报期日"),
                sources,
                "report",
                False,
                summary,
                report_category=category,
            )
            node.update(
                status="前瞻线索" if category == "rumors_outlook" else "报道线索",
                report_id=rid,
                atlas_path="/products?" + urlencode({"node": identifier, "level": "materials"}),
                report_parse_id=row["parse_id"],
                report_sha256=row["sha256"],
            )
            node.pop("reference_edition")
            rows.append(node)
            affected.add(row["parse_id"])
            stats["matched_news_revisions"] += 1
            if row["issue_date"] >= "2026-11-27":
                stats["increment_nodes"] += 1
        if affected and (errors := content_errors(root, db, parse_ids=tuple(sorted(affected)))):
            raise ValueError("Affected report evidence failed validation: " + "; ".join(errors[:8]))
        counts = db.execute("SELECT min(issue_date),max(issue_date),count(*) FROM issues").fetchone()
    return (
        rows,
        list(tracks.values()),
        {
            **stats,
            "issues": counts[2],
            "start": counts[0],
            "end": counts[1],
            "verified_parse_results": len(affected),
        },
    )


def build(data_root: Path) -> Record:
    archives = data_root / "curation-evidence"
    report_directory = report_root()
    source_dirs = (
        archives / "product-history-v23/raw",
        archives / "knowledge-v23/raw",
        archives / "history-preview-v22/raw",
        report_directory / "v22-research/raw",
        report_directory / "v22-model-audit-20261130/raw",
        report_directory / "v22-final-sources/raw",
    )
    v22 = read_json(SEEDS / "history-preview-v22-quality.json")
    original = read_json(SEEDS / "product-evolution-v1.json")
    receipts = {
        row["key"]: row
        for row in [
            *v22["source_observations"],
            *read_json(SEEDS / "product-sources-v23.json"),
            *read_json(SEEDS / "knowledge-source-observations-v23.json"),
        ]
    }
    used: set[str] = set()

    @cache
    def original_bytes(key: str) -> bytes:
        receipt = receipts[key]
        if not receipt.get("sha256") or "/notfound" in receipt.get("final_url", ""):
            raise ValueError(f"Product claim refers to an unavailable source: {key}")
        filename = str(receipt["sha256"]) + ".raw"
        root = next((p for p in source_dirs if (p / filename).is_file()), None)
        if root is None:
            raise FileNotFoundError(f"Product source {key} needs archived bytes {filename}")
        raw = (root / filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["sha256"] or len(raw) != receipt["bytes"]:
            raise ValueError(f"Product source bytes differ from receipt: {key}")
        used.add(key)
        return raw

    def sources(keys: str, title: str) -> list[Record]:
        found = []
        for cid in filter(None, keys.split(",")):
            key, _, fragment = cid.partition("#")
            original_bytes(key)
            obs = receipts[key]
            url = source_url(obs["url"] + ("#" + quote(fragment, safe="-_") if fragment else ""))
            if url is None:
                raise ValueError(f"Invalid product source URL: {key}")
            found.append(
                {
                    "url": url,
                    "display_title": title,
                    "kind": "官方资料",
                    "publisher": obs["publisher"],
                    "access_status": "accessed",
                    "accessed_on": obs["observed_at"],
                    "observation_key": key,
                    "content_sha256": obs["sha256"],
                }
            )
        if not found:
            raise ValueError(f"Product row has no source: {title}")
        return found

    items = []
    products: dict[str, Record] = {}
    tracks = []
    families = {}
    for pid, org, family, category, name, kind, day, clock, keys, aliases, summary, scope in tsv(
        "catalog", 12
    ):
        if pid in products or kind not in {"Product", "Platform", "Framework"}:
            raise ValueError(f"Invalid product identity: {pid}")
        track = "product-v23-" + pid
        published = timing(day, clock)
        docs = sources(keys, name)
        families[family] = {"id": family, "title": FAMILIES[family], "organization": ORGS[org]}
        product = {
            "id": pid,
            "anchor": track,
            "name": name,
            "kind": kind,
            "family": family,
            "organization": ORGS[org],
            "category": CATEGORIES[category],
            "aliases": list(filter(None, aliases.split(";"))),
            "track": track,
            "time": published,
            "summary": summary,
            "scope": scope,
            "sources": docs,
            **({"state": STATE[pid]} if pid in STATE else {}),
        }
        products[pid] = product
        tracks.append(
            {
                "id": track,
                "label": name,
                "organization": ORGS[org],
                "kind": "Framework" if kind == "Framework" else "Product",
                "category": CATEGORIES[category],
            }
        )
        items.append(
            product_node(product, track, name, published, docs, "product", True, summary, scope=scope)
        )

    models = {
        row["id"]: row
        for row in read_json(SEEDS / "model-evolution-v1.json")["items"] + v22["models"]["items"]
    }
    concepts = {row["id"]: row for row in read_json(SEEDS / "engineering-concepts-v1.json")["concepts"]}
    for pid, eid, day, role, major, title, keys, model_keys, tech_keys, scope, summary, change in tsv(
        "stages", 12
    ):
        product = products[pid]
        model_ids = model_keys.split(";") if model_keys else []
        concept_ids = tech_keys.split(";") if tech_keys else []
        if not set(model_ids) <= models.keys() or not set(concept_ids) <= concepts.keys():
            raise ValueError(f"Unresolved product relation: {pid}/{eid}")
        if any(models[key]["organization"] != product["organization"] for key in model_ids):
            raise ValueError(f"Cross-publisher model relation requires explicit review: {pid}/{eid}")
        refs = [
            {
                "kind": "model",
                "id": key,
                "title": models[key]["english"],
                "label": "该阶段公布的应用／服务型号" if role == "model" else "发行方资料所关联的型号",
            }
            for key in model_ids
        ] + [
            {"kind": "technology", "id": key, "title": concepts[key]["title"], "label": "对应的产品技术范式"}
            for key in concept_ids
        ]
        if related := PRODUCT_RELATIONS.get((pid, eid)):
            target, stage, label = related
            ref_id = products[target]["anchor"] + ("-" + stage if stage else "")
            refs.append({"kind": "product", "id": ref_id, "title": products[target]["name"], "label": label})
        node = product_node(
            product,
            f"product-v23-{pid}-{eid}",
            title,
            timing(day, ROLES[role]),
            sources(keys, title),
            role,
            major == "1",
            summary,
            scope=scope,
            change=change,
            refs=refs,
        )
        items.append(node)

    logs = (
        ("oa-chat-notes", "chatgpt", "ChatGPT"),
        ("oa-enterprise-notes", "chatgpt", "Enterprise / Edu"),
        ("k-code-log", "kimi-code", "Kimi Code"),
        ("k-work-notes", "kimi-work", "Kimi Work"),
    )
    log_notes = {
        (key, normalized(title)): (summary, change) for key, title, summary, change in tsv("log-notes", 4)
    }
    log_stages = {
        "introducing the codex app": "mac",
        "codex app on windows": "win",
        "plugins in codex": "plugins",
    }
    stages = {node["id"]: node for node in items}
    for key, pid, scope in logs:
        records = release_headings(key, original_bytes(key))
        if not records:
            raise ValueError(f"Dated headings not found in registered product release log: {key}")
        for day, title, fragment in records:
            digest = hashlib.sha256(f"{key}|{day}|{title}".encode()).hexdigest()[:16]
            name = title[:112]
            ref = key + ("#" + fragment if fragment else "")
            label = normalized(title)
            codex = pid == "chatgpt" and (
                label in log_stages or re.match(r"(?:codex\b|updates to codex\b|.* plugins in codex$)", label)
            )
            product = products["codex" if codex else pid]
            canonical = stages.get(f"product-v23-codex-{log_stages.get(label, '')}")
            summary, change = log_notes.get(
                (key, label),
                log_notes.get(("oa-chat-notes", label), ("", "")) if codex else ("", ""),
            )
            docs = sources(ref, name)
            if canonical:
                for source in docs:
                    if all(existing["url"] != source["url"] for existing in canonical["sources"]):
                        canonical["sources"].append(source)
            items.append(
                product_node(
                    product,
                    f"product-v23-log-{digest}",
                    name,
                    timing(day, "官方更新日志"),
                    docs,
                    "log",
                    False,
                    summary,
                    scope=scope,
                    change=change,
                    topic=log_topic(title),
                    **({"canonical_stage": canonical["id"]} if canonical else {}),
                )
            )

    for key, pid in (
        ("claude-code-releases", "claude-code"),
        ("gemini-cli-releases", "gemini-cli"),
        ("qwen-code-releases", "qwen-code"),
    ):
        for release in json.loads(original_bytes(key)):
            version = release["tag_name"]
            day = release["published_at"][:10]
            if release["prerelease"] or not re.fullmatch(r"v\d+\.\d+\.\d+", version) or day > AS_OF:
                continue
            summary, change = log_notes.get((key, version), ("", ""))
            docs = sources(key, products[pid]["name"] + " · " + version)
            url = source_url(release["html_url"])
            if url is None:
                raise ValueError(f"Invalid release URL: {key}/{version}")
            docs[0]["url"] = url
            items.append(
                product_node(
                    products[pid],
                    f"product-v23-log-{pid}-{version}",
                    version,
                    timing(day, "GitHub 正式版本记录"),
                    docs,
                    "log",
                    False,
                    summary,
                    change=change,
                    scope="正式标签，逐项可用性依版本说明",
                )
            )

    old = {row["id"]: row for row in original["items"] + v22["products"]["items"]}
    by_track: dict[str, Record] = {}
    for legacy_track, product_id in tsv("legacy-links", 2):
        by_track[legacy_track] = products[product_id]
    links = {}
    for identifier, row in old.items():
        if linked_product := by_track.get(row["track"]):
            if linked_product["organization"] != row["organization"]:
                raise ValueError(f"Legacy product organization differs: {identifier}")
            links[identifier] = {"product_id": linked_product["id"], "track": linked_product["track"]}
    reports, report_tracks, report_stats = report_nodes(data_root, products)
    items.extend(reports)
    node_ids = {row["id"] for row in items}
    if len(node_ids) != len(items):
        raise ValueError("Duplicate product history node IDs")
    if any(
        ref["kind"] == "product" and ref["id"] not in node_ids
        for row in items
        for ref in row["product"].get("refs", [])
    ):
        raise ValueError("Unresolved product migration target")
    items.sort(key=lambda row: ((row["time"] or {}).get("value", "9999"), row["id"]))
    result = {
        "format": "juya-product-history-1",
        "edition": EDITION,
        "as_of": AS_OF,
        "families": families,
        "products": products,
        "tracks": tracks + report_tracks,
        "items": items,
        "linked_nodes": links,
        "legacy_tracks": {key: value["track"] for key, value in by_track.items()},
        "roles": ROLES,
        "source_keys": sorted(used),
        "report_coverage": report_stats,
        "gaps": GAPS,
    }
    check_safe(result)
    return result


def coverage(history: Record) -> tuple[Record, str]:
    items = history["items"]
    grouped = {}
    lines = [
        "# JUYA V2.3 七机构产品覆盖清单",
        "",
        f"史料版次 `{history['edition']}`，截至 {history['as_of']}。",
        "公开时间区分首发、预览、日志和资料观察。日报条目使用期日、报道资格与原引用。",
        "",
        "| 机构 | 独立产品 | 开发平台和工具包 | 重点阶段 | 官方更新条目 | 日报观察 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for organization in ORGS.values():
        products = [p for p in history["products"].values() if p["organization"] == organization]
        rows = [row for row in items if row["organization"] == organization]
        counts = Counter(row["product"]["role"] for row in rows)
        primary = sum(row["product"]["primary"] and row["product"]["role"] != "product" for row in rows)
        independent = sum(product["kind"] == "Product" for product in products)
        grouped[organization] = {
            "products": len(products),
            "independent_products": independent,
            "primary_stages": primary,
            "roles": dict(counts),
            "undated_products": [p["id"] for p in products if not p["time"]],
        }
        lines.append(
            f"| {organization} | {independent} | {len(products) - independent} |"
            f" {primary} | {counts['log']} | {counts['report']} |"
        )
    references = [
        {
            "node_id": row["id"],
            "product_id": row["product"]["product_id"],
            "time": row["time"],
            "references": row["product"]["refs"],
            "sources": [source["url"] for source in row["sources"]],
        }
        for row in items
        if row["product"].get("refs")
    ]
    roles = dict(Counter(row["product"]["role"] for row in items))
    data = {
        "edition": history["edition"],
        "as_of": history["as_of"],
        "product_count": len(history["products"]),
        "family_count": len(history["families"]),
        "old_nodes_mapped": len(history["linked_nodes"]),
        "role_counts": roles,
        "organizations": grouped,
        "relation_counts": dict(Counter(ref["kind"] for group in references for ref in group["references"])),
        "relations": references,
        "report_coverage": history["report_coverage"],
        "gaps": history["gaps"],
    }
    reports = history["report_coverage"]
    lines.extend(
        [
            "",
            f"共 {data['product_count']} 个产品或开发入口、{data['family_count']} 个产品家族。",
            f"逐期扫描 {reports['issues']} 期日报，范围 {reports['start']} 至 {reports['end']}。"
            f"读取 {reports['scanned_news_revisions']} 条结构化新闻，"
            f"收录 {roles.get('report', 0)} 条产品观察，"
            f"其中最近四期对应 {reports.get('increment_nodes', 0)} 条。",
            "信息源检索同时支持日报原条目及其产品节点。",
        ]
    )
    for organization in ORGS.values():
        lines.extend(["", f"## {organization}", ""])
        for product in history["products"].values():
            if product["organization"] != organization:
                continue
            day = (product["time"] or {}).get("value", "日期待补")
            stages = [
                row
                for row in items
                if row["product"]["product_id"] == product["id"]
                and row["product"]["primary"]
                and row["product"]["role"] != "product"
            ]
            lines.append(
                f"- **{product['name']}** · {day}。{product['summary']} "
                f"[原始资料](<{product['sources'][0]['url']}>)"
            )
            for row in stages:
                lines.append(
                    f"  - {row['time']['value']} · {row['title']}。{row['summary']} "
                    f"[出处](<{row['sources'][0]['url']}>)"
                )
        lines.extend(["", f"持续补查范围。{history['gaps'][organization]}"])
    return data, "\n".join(lines) + "\n"
