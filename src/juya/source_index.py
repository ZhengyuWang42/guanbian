"""Versioned, read-only source metadata. Source lookup never projects historical facts."""

import hashlib
import json
import re
import sqlite3
import unicodedata
from calendar import monthrange
from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime
from functools import cache
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from juya.evolution import validate_evidence
from juya.query import connection
from juya.remote_content import archived_label, legacy_fork_url
from juya.temporal import SHANGHAI

INDEX_VERSION = "juya-sources-1"
RECENT_REPORTS = 24
RESEARCH_EDITIONS = (
    "25",
    "26",
    "27a",
    "27b",
    "27c",
    "27d",
    "27d-2",
    "27e",
    "27e-2",
    "28",
    "292",
    "293",
    "294",
    "294-2",
    "295",
    "295-2",
    "210-1",
)
PRODUCT_PAGE_EDITIONS = (
    "product-history-v29-",
    "product-history-v292-",
    "product-history-v294-",
    "product-history-v210-",
)
ATLAS_SEEDS = {
    "history": "history-milestones-v1.json",
    "history_titles": "history-source-titles-v2.json",
    "engineering": "engineering-concepts-v1.json",
    "models": "model-evolution-v1.json",
    "products": "product-evolution-v1.json",
}
PRIVATE_TEXT = re.compile(
    r"(?i)(?:(?<![a-z])[a-z]:[\\/]|file://|\\\\[a-z]|(?<![a-z0-9._-])/(?:Users|home)/|sk-[a-z0-9_-]{20,})"
)
Kind = Literal["report", "reference", "official", "curated"]
DateRole = Literal["issue", "document", "observation", "node"]
Entry = dict[str, Any]


class SourceFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=200)
    kind: Kind | None = None
    date_role: DateRole = "document"
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=12, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    include_issues: bool = False

    @field_validator("start_date", "end_date")
    @classmethod
    def day(cls, value: str | None) -> str | None:
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Expected YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def ordered_dates(self) -> "SourceFilters":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Date range reversed")
        return self


def check_safe(value: Any, key: str = "") -> None:
    """Fail closed on unsafe API extensions rather than silently exporting new full-text fields."""
    forbidden = {
        "body",
        "raw",
        "raw_path",
        "full_text",
        "html",
        "content_html",
        "api_key",
        "password",
        "token",
    }
    if isinstance(value, dict):
        for name, item in value.items():
            if name.lower() in forbidden:
                raise ValueError(f"Forbidden export field: {name}")
            check_safe(item, name)
    elif isinstance(value, list):
        for item in value:
            check_safe(item, key)
    elif isinstance(value, str):
        if PRIVATE_TEXT.search(value):
            raise ValueError("Potential private path or credential in API response")
        limits = {"news_excerpt": 400, "quote": 600, "excerpt": 240}
        if key in limits and len(value) > limits[key]:
            raise ValueError("Evidence excerpt exceeds API short-quote limit")


def load_atlas(
    *,
    history_preview: bool = False,
    product_history: bool = False,
    knowledge: bool = False,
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
) -> dict[str, Any]:
    model_family_evolution = model_family_evolution or model_semantic_quality
    product_semantic_quality = product_semantic_quality or model_family_evolution
    product_history_depth = product_history_depth or product_semantic_quality
    history_technology_depth = history_technology_depth or product_history_depth
    knowledge_semantics = knowledge_semantics or history_technology_depth
    knowledge_evolution = knowledge_evolution or knowledge_semantics
    evolution_version = "292-2" if knowledge_semantics else "292-1"
    reading_version = "293-1" if history_technology_depth else evolution_version
    product_version = (
        "294-2" if product_semantic_quality else "294-1" if product_history_depth else evolution_version
    )
    knowledge_version = product_version if product_history_depth else reading_version
    if model_family_evolution:
        reading_version = knowledge_version = "295-2" if model_semantic_quality else "295-1"
    product_quality = product_quality or knowledge_evolution
    product_ux = product_ux or product_quality
    integrated_knowledge = integrated_knowledge or product_ux
    seed_dir = Path(__file__).resolve().parents[2] / "seeds"
    atlas = {
        key: json.loads((seed_dir / name).read_text(encoding="utf-8")) for key, name in ATLAS_SEEDS.items()
    }
    if knowledge_evolution:
        presentation_version = (
            "295-1"
            if model_family_evolution
            else ("294-1" if product_semantic_quality else knowledge_version)
        )
        presentation_file = seed_dir / f"presentation-v{presentation_version}.json"
        atlas["presentation"] = json.loads(presentation_file.read_bytes())
    if history_preview or global_models or global_products or integrated_knowledge:
        preview_file = (
            f"history-preview-v{reading_version}.json"
            if knowledge_evolution
            else "history-preview-v29-1.json"
            if product_ux
            else "history-preview-v28-1.json"
            if integrated_knowledge
            else "history-preview-v27d-2.json"
            if global_models or global_products
            else "history-preview-v22-quality.json"
        )
        preview = json.loads((seed_dir / preview_file).read_text(encoding="utf-8"))
        if preview.get("format") != "juya-history-preview-1":
            raise ValueError("Unrecognized atlas history preview")
        check_safe(preview)
        atlas["history_preview"] = preview
    if product_history or global_products or integrated_knowledge:
        product_file = (
            f"product-history-v{product_version}.json"
            if knowledge_evolution
            else "product-history-v29-2.json"
            if product_quality
            else "product-history-v29-1.json"
            if product_ux
            else "product-history-v28-1.json"
            if integrated_knowledge
            else "product-history-v27e-2.json"
            if global_products
            else "product-history-v23.json"
        )
        history = json.loads((seed_dir / product_file).read_text(encoding="utf-8"))
        if history.get("format") != "juya-product-history-1":
            raise ValueError("Unrecognized atlas product history")
        check_safe(history)
        atlas["product_history"] = history
    if any(
        (
            knowledge,
            knowledge_depth,
            knowledge_coverage,
            interactive_knowledge,
            foundations_knowledge,
            llm_core_knowledge,
            engineering_knowledge,
            global_models,
            global_products,
            integrated_knowledge,
        )
    ):
        version = (
            knowledge_version
            if knowledge_evolution
            else "28-1"
            if integrated_knowledge
            else "27e-2"
            if global_products
            else "27d-2"
            if global_models
            else "27c"
            if engineering_knowledge
            else "27b"
            if llm_core_knowledge
            else "27a"
            if foundations_knowledge
            else "26"
            if interactive_knowledge
            else "25"
            if knowledge_coverage
            else "24"
            if knowledge_depth
            else "23"
        )
        filename = f"knowledge-v{version}.json"
        research = json.loads((seed_dir / filename).read_text(encoding="utf-8"))
        if research.get("format") != "juya-knowledge-1":
            raise ValueError("Unrecognized atlas knowledge edition")
        check_safe(research)
        atlas["knowledge"] = research
    return atlas


def public_text(value: str | None, limit: int = 240) -> str:
    if not value or PRIVATE_TEXT.search(value):
        return ""
    return " ".join(value.split())[:limit]


def source_url(value: str | None) -> str | None:
    if (
        not value
        or len(value) > 2048
        or re.search(r"[\s\\\x00-\x1f\x7f]", value)
        or PRIVATE_TEXT.search(value)
    ):
        return None
    try:
        u = urlsplit(value)
        if u.scheme not in {"https", "http"} or not u.hostname or u.username is not None:
            return None
        if u.port not in {None, 80 if u.scheme == "http" else 443}:
            return None
        sensitive = {"token", "access_token", "api_key", "apikey", "password", "signature", "x-amz-signature"}
        if any(key.lower() in sensitive or PRIVATE_TEXT.search(v) for key, v in parse_qsl(u.query)):
            return None
        return value
    except ValueError:
        return None


def canonical(value: str | None) -> str | None:
    if value is None:
        return None
    u = urlsplit(value)
    return urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", u.query, ""))


def host(url: str | None) -> str:
    return (urlsplit(url).hostname or "") if url else ""


def date_field(
    role: DateRole, value: str | None, precision: str | None = None, label: str = ""
) -> Entry | None:
    if not value or precision == "unknown":
        return None
    try:
        precision = precision or {4: "year", 7: "month", 10: "day"}.get(len(value), "instant")
        if precision == "year":
            start, end = date(int(value), 1, 1), date(int(value), 12, 31)
        elif precision == "month":
            start = date.fromisoformat(value + "-01")
            end = start.replace(day=monthrange(start.year, start.month)[1])
        elif precision == "instant" or (precision == "upper_bound" and len(value) > 10):
            observed = datetime.fromisoformat(value)
            if observed.utcoffset() is None:
                return None
            observed = observed.astimezone(SHANGHAI)
            value = observed.isoformat()
            start = end = observed.date()
        else:
            start = end = date.fromisoformat(value)
    except (ValueError, OverflowError):
        return None
    return {
        "role": role,
        "value": value,
        "precision": precision,
        "label": label,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


def dates(*fields: Entry | None) -> list[Entry]:
    return [field for field in fields if field is not None]


def document_date(declared: str | None, quote: str | None) -> Entry | None:
    # The evidence reader has checked the exact bytes before passing a date marker here.
    field = date_field("document", declared)
    if field or not quote:
        return field
    marker = re.fullmatch(r"([A-Za-z]{3}) (\d{1,2}), (\d{4})", quote)
    if marker:
        month, day, year = marker.groups()
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        if month in months:
            quote = f"{year}-{months.index(month) + 1:02d}-{int(day):02d}"
    return date_field("document", quote)


def access(state: str, at: str | None, note: str = "", last_success: str | None = None) -> Entry:
    return {"state": state, "at": at, "note": note, "last_success": last_success}


def entry(
    identifier: str,
    kind: Kind,
    title: str,
    url: str | None,
    version: str,
    *,
    publisher: str = "",
    archive: str = "",
    category: str = "",
    topics: Iterable[str] = (),
    times: Iterable[Entry] = (),
    storage: str = "link_only",
    observation: Entry | None = None,
    **details: Any,
) -> Entry:
    return {
        "id": identifier,
        "kind": kind,
        "title": public_text(title) or "标题未登记",
        "url": url,
        "canonical_url": canonical(url),
        "host": host(url),
        "version": version,
        "publisher": public_text(publisher),
        "archive": public_text(archive),
        "category": public_text(category),
        "topics": [t for topic in topics if (t := public_text(topic))],
        "dates": list(times),
        "storage": storage,
        "access": observation or access("unobserved", None),
        **details,
    }


def archive_entries(c: sqlite3.Connection) -> tuple[dict[str, Entry], dict[str, Entry]]:
    observations: dict[tuple[str, str], Entry] = {}
    for row in c.execute(
        "SELECT source_id,url,finished_at,status,http_status FROM fetches WHERE finished_at IS NOT NULL "
        "ORDER BY finished_at,id"
    ):
        key = row["source_id"], row["url"]
        previous = observations.get(key, {})
        success = row["status"] in {"stored", "unchanged"}
        observations[key] = access(
            "observed" if success else "unavailable",
            row["finished_at"],
            f"HTTP {row['http_status']}" if row["http_status"] else "未取得归档响应",
            row["finished_at"] if success else previous.get("last_success"),
        )

    reports = {}
    for row in c.execute(
        "SELECT n.item_id,n.result_id,n.title,p.parser_version,i.issue_date,i.id AS issue_id,"
        "v.id AS version_id,v.url,v.source_id,v.sha256,v.upstream_commit,v.verification,"
        "s.name AS archive,s.license,ps.raw_name,ps.category "
        "FROM news_revisions n JOIN parsed_issues p ON p.id=n.result_id "
        "JOIN issues i ON i.id=p.issue_id JOIN versions v ON v.id=p.version_id "
        "JOIN sources s ON s.id=v.source_id LEFT JOIN parsed_sections ps "
        "ON ps.result_id=n.result_id AND ps.id=n.section_id "
        "ORDER BY i.issue_date DESC,n.number,n.item_id,n.result_id"
    ):
        identifier = report_id(row["result_id"], row["item_id"])
        observed = observations.get((row["source_id"], row["url"]))
        reports[identifier] = entry(
            identifier,
            "report",
            (
                archived_label(identifier, row["issue_date"], "橘鸦日报归档", row["category"] or "")
                if legacy_fork_url(row["url"])
                else row["title"]
            ),
            source_url(row["url"]),
            f"归档 v{row['version_id']} / {row['parser_version']}",
            publisher="橘鸦 Juya",
            archive=row["archive"],
            category=row["raw_name"] or "日报条目",
            topics=(row["category"],),
            times=dates(
                date_field("issue", row["issue_date"]),
                date_field("observation", observed["at"]) if observed else None,
            ),
            storage="archived",
            observation=observed,
            license=public_text(row["license"]),
            archive_source=row["source_id"],
            archive_sha=row["sha256"],
            archive_commit=row["upstream_commit"],
            issue_id=str(row["issue_id"]),
            provenance=row["verification"],
        )

    links: dict[str, Entry] = {}
    for row in c.execute(
        "SELECT id,result_id,item_id,url,role FROM source_links WHERE role IN ('primary','related','inline') "
        "ORDER BY result_id,item_id,CASE role WHEN 'primary' THEN 0 ELSE 1 END,start_byte,id"
    ):
        url = source_url(row["url"])
        if url is None:
            continue
        parent = reports[report_id(row["result_id"], row["item_id"])]
        identifier = f"link-{row['result_id']}-{row['item_id']}-{digest(url)[:20]}"
        if identifier not in links:
            links[identifier] = entry(
                identifier,
                "reference",
                f"引自《{parent['title']}》",
                url,
                parent["version"],
                archive=parent["archive"],
                category="日报引用",
                topics=parent["topics"],
                times=[t for t in parent["dates"] if t["role"] == "issue"],
                parent_id=parent["id"],
                occurrences=[],
            )
        links[identifier]["occurrences"].append({"id": row["id"], "role": row["role"]})
    return reports, links


def report_id(parse_id: str, news_id: str) -> str:
    return f"report-{parse_id}-{news_id}"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def assessment_entries(c: sqlite3.Connection) -> tuple[dict[str, Entry], dict[str, Entry]]:
    by_url: dict[str, Entry] = {}
    by_doc: dict[str, Entry] = {}
    exists = c.execute("SELECT 1 FROM sqlite_master WHERE name='source_assessments'").fetchone()
    if exists:
        for row in c.execute("SELECT data_json FROM source_assessments ORDER BY recorded_at,id"):
            data = json.loads(row[0])
            if data.get("document_id"):
                by_doc[data["document_id"]] = data
            for value in {data.get("original_url"), data.get("final_url")}:
                url = source_url(value)
                if url:
                    by_url[url] = data
    return by_url, by_doc


def assessment_access(data: Entry) -> Entry:
    status = data.get("http_status")
    state = (
        "observed"
        if data.get("document_id")
        else "unavailable"
        if status is None or status >= 400
        else "observed"
    )
    note = f"HTTP {status}" if status is not None else "未取得来源响应"
    return access(state, data["observed_at"], note)


def evidence_entries(
    root: Path, c: sqlite3.Connection, reports: dict[str, Entry], assessed: dict[str, Entry]
) -> dict[str, Entry]:
    uses: dict[str, list[Entry]] = {}
    for row in c.execute(
        "SELECT DISTINCT ae.evidence_id,er.event_id FROM assertion_evidence ae "
        "JOIN assertion_revisions ar ON ar.id=ae.assertion_revision_id "
        "JOIN event_revisions er ON er.id=ar.revision_id ORDER BY ae.evidence_id,er.event_id"
    ):
        uses.setdefault(row[0], []).append({"event_id": row[1], "evidence_id": row[0]})
    documents = {}
    for row in c.execute(
        "SELECT e.id AS evidence_id,e.data_json,d.id,d.url,d.sha256,d.observed_at FROM evidence e "
        "LEFT JOIN evidence_documents d ON d.id=e.document_id ORDER BY d.id,e.id"
    ):
        links = uses.get(row["evidence_id"])
        if not links:
            continue
        proof = json.loads(row["data_json"])
        if proof["id"] != row["evidence_id"]:
            raise ValueError("Evidence identity mismatch in source index")
        validate_evidence(root, c, proof)
        parent = reports[report_id(proof["parse_id"], proof["news_id"])]
        parent.setdefault("event_links", []).extend(links)
        if proof["qualification"] != "official_statement":
            continue
        identifier = f"official-{row['id']}"
        data = assessed.get(row["id"], {})
        if data and (data["sha256"], data["original_url"], data["observed_at"]) != (
            row["sha256"],
            row["url"],
            row["observed_at"],
        ):
            raise ValueError("Source assessment does not match the saved document version")
        published = document_date(data.get("declared_publication_date"), proof.get("date_quote"))
        if identifier not in documents:
            documents[identifier] = entry(
                identifier,
                "official",
                parent["title"],
                source_url(row["url"]),
                f"快照 {row['id']}",
                publisher=data.get("publisher") or "",
                category="官方声明",
                times=dates(
                    published,
                    date_field("observation", row["observed_at"], "upper_bound"),
                ),
                storage="saved",
                observation=access("observed", row["observed_at"]),
                sha256=row["sha256"],
                excerpt=public_text(proof.get("quote")),
                resolved_url=source_url(data.get("final_url")),
                date_quote=public_text(proof.get("date_quote"), limit=96),
                parents=[],
                event_links=[],
                title_basis="使用关联日报标题索引",
            )
        doc = documents[identifier]
        if published and published not in doc["dates"]:
            doc["dates"].append(published)
        if parent["id"] not in doc["parents"]:
            doc["parents"].append(parent["id"])
            doc["topics"].append(parent["title"])
        doc["event_links"].extend(links)
    return documents


@cache
def knowledge_source_urls(version: int | str) -> set[str]:
    root = Path(__file__).resolve().parents[2]
    version = str(version)
    version = {"28": "28-1", "292": "292-2", "293": "293-1", "294": "294-1", "295": "295-1"}.get(
        version, version
    )
    research = json.loads((root / f"seeds/knowledge-v{version}.json").read_bytes())
    return {
        url
        for row in research["articles"]
        for ref in [
            *row["sources"],
            *(research["external"][key] for key in row["external"]),
            *(ref for observation in row.get("observations", []) for ref in observation.get("citations", [])),
        ]
        if (url := source_url(ref["url"]))
    }


def research_version(edition: str) -> str | None:
    if re.fullmatch(r"knowledge-v210-[1-9]\d*", edition):
        return "210-1"
    if (version := edition.removeprefix("knowledge-v")) in RESEARCH_EDITIONS:
        return version
    return next(
        (version for version in RESEARCH_EDITIONS if edition.startswith(f"knowledge-v{version}-")), None
    )


def curated_entries(atlas: dict[str, Any], observed: dict[str, Entry]) -> dict[str, Entry]:
    result = {}
    existing_by_url: dict[str, str] = {}
    groups = (
        ("history", "items", "history", "milestone_id", "milestone", "历史里程碑"),
        ("engineering", "observations", "paradigms", "id", "observation", "技术范式"),
        ("engineering", "concepts", "paradigms", "id", "concept", "技术范式"),
        ("models", "items", "models", "id", "node", "模型演化"),
        ("products", "items", "products", "id", "node", "产品演化"),
        ("models", "relations", "models", "from", "node", "模型演化"),
        ("products", "relations", "products", "from", "node", "产品演化"),
        ("knowledge", "articles", "knowledge", "id", "", "研究正文"),
    )
    preview = atlas.get("history_preview")
    for seed, field, route, key, parameter, group in groups:
        if seed not in atlas:
            continue
        nodes = [(node, atlas[seed]["edition"], "JUYA 策展") for node in atlas[seed][field]]
        if preview and seed != "history" and field in ("observations", "items"):
            additions = [
                {**node, "sources": patched["sources"]}
                for node in atlas[seed][field]
                if (patched := preview.get("supplements", {}).get(seed, {}).get(node[key]))
            ] + preview[seed][field]
            if seed == "engineering" and field == "observations":
                additions.extend(preview[seed].get("timeline", []))
            nodes.extend(
                (node, node.get("reference_edition", preview["edition"]), "JUYA 史料待审")
                for node in additions
            )
        if seed == "products" and field == "items" and (product_history := atlas.get("product_history")):
            edition = product_history["edition"]
            v29 = edition.startswith(PRODUCT_PAGE_EDITIONS)
            previous_edition = (
                product_history.get("previous_edition")
                if edition.startswith("product-history-v28-")
                else None
            )
            if v29:
                previous_edition = "product-history-v27e-2"
            nodes.extend(
                (
                    row,
                    row["reference_edition"]
                    if row.get("reference_edition") == edition
                    or (
                        v29
                        and row.get("reference_edition")
                        in {
                            "product-history-v28-1",
                            "product-history-v29-1",
                            "product-history-v29-2",
                            "product-history-v292-1",
                            "product-history-v292-2",
                            "product-history-v294-1",
                            "product-history-v294-2",
                        }
                    )
                    else previous_edition or edition,
                    "JUYA 史料待审",
                )
                for row in product_history["items"]
                if not row.get("report_id")
            )
        for node, edition, archive in nodes:
            version = research_version(edition) if seed == "knowledge" else None
            sources = list(node.get("sources", []))
            if seed == "knowledge":
                path = f"/{route}/{node[key]}"
                archive = "JUYA 史料待审"
                sources.extend(atlas[seed]["external"][label] for label in node["external"])
                for observation in node.get("observations", []):
                    for citation in observation.get("citations", []):
                        sources.append(
                            {
                                "url": citation["url"],
                                "display_title": f"{node['title']} · {observation['field']}",
                                "kind": "外部项目提供的字段出处",
                            }
                        )
            else:
                path = f"/{route}?" + urlencode({parameter: node[key]})
            node_title = node.get("title") or node["type"]
            time = node.get("time") or {}
            precision = time.get("precision")
            node_date = date_field(
                "observation" if precision == "upper_bound" else "node",
                time.get("value"),
                precision,
                time.get("role", ""),
            )
            for source in sources:
                url = source_url(source["url"])
                if url is None:
                    continue
                title = source.get("display_title") or atlas["history_titles"].get(url) or node_title
                source_edition = edition
                if version and "index_edition" not in source:
                    for previous in RESEARCH_EDITIONS[: RESEARCH_EDITIONS.index(version)]:
                        if url in knowledge_source_urls(previous):
                            source_edition = (
                                "knowledge-v292-2"
                                if previous == "292"
                                else f"knowledge-v{previous}"
                                if previous.endswith("-2")
                                else f"knowledge-v{previous}-1"
                            )
                            break
                source_edition = source.get("index_edition", source_edition)
                identifier = f"curated-{source_edition}-{digest(url)[:20]}"
                if seed == "knowledge":
                    identifier = existing_by_url.get(url, identifier)
                # A new daily observation must not claim existing article citations
                # just because the vendor reuses a rolling changelog URL.
                elif (daily_edition := re.fullmatch(r"v210-([0-9]+)", source_edition)) and int(
                    daily_edition[1]
                ) >= 8:
                    pass
                elif source_edition not in {
                    "knowledge-v292-1",
                    "knowledge-v292-2",
                    "knowledge-v293-1",
                    "knowledge-v294-1",
                    "knowledge-v294-2",
                    "knowledge-v295-1",
                    "knowledge-v295-2",
                } and not (
                    source_edition.startswith(
                        (
                            "history-preview-v29-",
                            "history-preview-v292-",
                            "history-preview-v293-",
                            "history-preview-v295-",
                            "product-history-v29-",
                            "product-history-v292-",
                            "product-history-v294-",
                        )
                    )
                    or (node.get("reference_edition") or "").startswith(
                        (
                            "history-preview-v29-",
                            "history-preview-v292-",
                            "history-preview-v293-",
                            "history-preview-v295-",
                            "product-history-v29-",
                            "product-history-v292-",
                            "product-history-v294-",
                        )
                    )
                ):
                    existing_by_url.setdefault(url, identifier)
                if identifier not in result:
                    observed_on = source.get("accessed_on")
                    observation = (
                        access("observed", observed_on) if source.get("access_status") == "accessed" else None
                    )
                    if url in observed:
                        observation = assessment_access(observed[url])
                    result[identifier] = entry(
                        identifier,
                        "curated",
                        title,
                        url,
                        source_edition,
                        publisher=source.get("publisher", ""),
                        archive=archive,
                        category=source.get("kind") or source.get("quality") or group,
                        observation=observation,
                        storage=(
                            "saved"
                            if (
                                source_edition
                                in {
                                    "knowledge-v27b-1",
                                    "knowledge-v27c-1",
                                    "knowledge-v27d-1",
                                    "knowledge-v27d-2",
                                    "knowledge-v27e-1",
                                    "knowledge-v27e-2",
                                    "knowledge-v28-1",
                                    "knowledge-v292-1",
                                    "knowledge-v292-2",
                                    "knowledge-v293-1",
                                    "knowledge-v294-1",
                                    "knowledge-v294-2",
                                    "knowledge-v295-1",
                                    "knowledge-v295-2",
                                }
                                or research_version(source_edition) == "210-1"
                            )
                            and source.get("content_sha256")
                            else "link_only"
                        ),
                        **({"license": source["license"]} if source.get("license") else {}),
                        times=dates(
                            date_field("document", source.get("document_date")),
                            date_field("observation", observation["at"]) if observation else None,
                        ),
                        atlas_links=[],
                    )
                record = result[identifier]
                reference = {
                    "path": path,
                    "title": node_title,
                    "group": "史料待审 · " + group if archive == "JUYA 史料待审" else group,
                    "revision": node.get("content_version")
                    or node.get("reference_edition")
                    or (edition if seed == "knowledge" else None),
                }
                if reference not in record["atlas_links"]:
                    record["atlas_links"].append(reference)
                if seed == "products" and atlas.get("product_history", {}).get("edition", "").startswith(
                    PRODUCT_PAGE_EDITIONS
                ):
                    product_id = node.get("product", {}).get("product_id")
                    if product_id:
                        profile = {
                            "path": f"/products/{product_id}?"
                            + urlencode({"tab": "updates", "update": node[key]})
                            if precision in {"day", "month", "year"}
                            else f"/products/{product_id}",
                            "title": node_title,
                            "group": "产品更新",
                            "revision": reference["revision"],
                        }
                        if profile not in record["atlas_links"]:
                            record["atlas_links"].append(profile)
                if node_date and source.get("kind") != "外部知识来源" and node_date not in record["dates"]:
                    record["dates"].append(node_date)
                record["topics"].extend(
                    t
                    for t in (
                        title,
                        node_title,
                        group,
                        node.get("english"),
                        node.get("organization"),
                        node.get("domain"),
                        node.get("category") if seed == "history" and atlas[seed].get("directions") else None,
                        *node.get("aliases", []),
                        *node.get("modalities", []),
                        *node.get("scenarios", []),
                    )
                    if t and t not in record["topics"] and public_text(t)
                )
    for failure in atlas["history"]["source_failures"]:
        url = source_url(failure["url"])
        if url:
            edition = atlas["history"]["edition"]
            identifier = f"curated-{edition}-{digest(url)[:20]}"
            observation = access("unavailable", failure["observed_on"], public_text(failure["outcome"]))
            record = result.setdefault(
                identifier,
                entry(
                    identifier,
                    "curated",
                    f"史料访问记录 · {host(url)}",
                    url,
                    edition,
                    category="史料访问记录",
                    archive="JUYA 策展",
                ),
            )
            record["access"] = observation
            record["dates"].extend(dates(date_field("observation", observation["at"])))
    for source in atlas.get("knowledge", {}).get("profile_observations", []):
        fingerprint = source["content_sha256"]
        identifier = "curated-profile-" + fingerprint
        if identifier in result or source["access_status"] != "accessed":
            raise ValueError("Invalid profile observation")
        result[identifier] = entry(
            identifier,
            "curated",
            source["display_title"],
            source["url"],
            source["index_edition"],
            publisher=source["publisher"],
            category=source["kind"],
            storage="saved",
            observation=access("observed", source["accessed_on"]),
            times=dates(date_field("observation", source["accessed_on"])),
            atlas_links=source["atlas_links"],
        )
    return result


def connect_research_reports(
    reports: dict[str, Entry], references: dict[str, Entry], curated: dict[str, Entry]
) -> set[str]:
    by_url: dict[str, dict[str, Entry]] = {}
    for record in curated.values():
        if not (url := canonical(record.get("url"))):
            continue
        # Access-failure records have no atlas subject and no backlink list.
        for link in record.get("atlas_links", []):
            if link["path"].startswith("/knowledge/"):
                by_url.setdefault(url, {})[link["path"]] = link
    linked = set()
    for reference in references.values():
        url = canonical(reference.get("url"))
        matches = by_url.get(url, {}) if url else {}
        if len(matches) != 1:
            continue
        link = {**next(iter(matches.values())), "group": "研究关联 · 共同出处"}
        report = reports[reference["parent_id"]]
        for entry in (reference, report):
            links = entry.setdefault("atlas_links", [])
            if link not in links:
                links.append(link)
            if link["title"] not in entry["topics"]:
                entry["topics"].append(link["title"])
        linked.add(report["id"])
    return linked


def connect_model_discoveries(
    atlas: dict[str, Any], reports: dict[str, Entry], references: dict[str, Entry]
) -> set[str]:
    preview = atlas.get("history_preview", {})
    discoveries = preview.get("daily_associations", [])
    if not discoveries:
        return set()
    models = {row["id"]: row for row in preview["models"]["items"]}
    research = atlas["knowledge"]
    article_ids = {row["id"] for row in research["articles"]}
    by_report_url: dict[tuple[str, str], list[Entry]] = {}
    for item in references.values():
        if (url := canonical(item["url"])) is not None:
            by_report_url.setdefault((item["parent_id"], url), []).append(item)
    selected = set()
    for row in discoveries:
        report_id, model_id = row["report"], row["model"]
        report = reports.get(report_id)
        origin = canonical(row["source"])
        originals = by_report_url.get((report_id, origin), []) if origin else []
        model = models.get(model_id)
        if not report or not originals or not model:
            # A frozen editorial may be opened beside an earlier local archive.
            continue
        article_id = "model-" + model_id
        links = [
            {
                "path": "/models?" + urlencode({"node": model_id}),
                "title": model["title"],
                "group": "模型演化 · 日报观察",
                "revision": preview["edition"],
            }
        ]
        if article_id in article_ids:
            links.append(
                {
                    "path": f"/knowledge/{article_id}",
                    "title": model["title"],
                    "group": "模型研究 · 日报观察",
                    "revision": research["edition"],
                }
            )
        for record in (report, *originals):
            for link in links:
                if link not in record.setdefault("atlas_links", []):
                    record["atlas_links"].append(link)
            for value in (model["title"], model["organization"]):
                if value not in record["topics"]:
                    record["topics"].append(value)
        selected.add(report_id)
    return selected


def connect_product_discoveries(
    atlas: dict[str, Any], reports: dict[str, Entry], references: dict[str, Entry]
) -> set[str]:
    history = atlas.get("product_history", {})
    associations = history.get("daily_associations", [])
    if not associations:
        return set()
    research = atlas["knowledge"]
    articles = {row["id"] for row in research["articles"]}
    nodes = {node["id"]: node for node in history["items"]}
    by_origin: dict[tuple[str, str | None], list[Entry]] = {}
    for item in references.values():
        by_origin.setdefault((item["parent_id"], canonical(item["url"])), []).append(item)
    selected = set()
    for observation in associations:
        identifier = observation["report"]
        report = reports.get(identifier)
        originals = by_origin.get((identifier, canonical(observation["source"])), [])
        node = nodes.get(observation["node"])
        if report is None or not originals or node is None:
            continue
        product_id = node["product"]["product_id"]
        anchor = history["products"][product_id]["anchor"]
        reading = "product-" + anchor
        links = [
            {
                "path": "/products?" + urlencode({"node": node["id"]}),
                "title": node["title"],
                "group": "产品演化 · 日报观察",
                "revision": history["edition"],
            },
        ]
        if reading in articles:
            links.append(
                {
                    "path": f"/knowledge/{reading}",
                    "title": node["english"],
                    "group": "产品研究 · 日报观察",
                    "revision": research["edition"],
                }
            )
        if history["edition"].startswith(PRODUCT_PAGE_EDITIONS):
            precision = (node.get("time") or {}).get("precision")
            path = f"/products/{product_id}"
            if precision in {"day", "month", "year"}:
                path += "?" + urlencode({"tab": "updates", "update": node["id"]})
            links.append(
                {
                    "path": path,
                    "title": history["products"][product_id]["name"],
                    "group": "产品主页",
                    "revision": history["edition"],
                }
            )
        for item in (report, *originals):
            item.setdefault("atlas_links", []).extend(
                link for link in links if link not in item["atlas_links"]
            )
        selected.add(identifier)
    return selected


def connect_knowledge_impact(
    knowledge: Entry, reports: dict[str, Entry], references: dict[str, Entry]
) -> set[str]:
    edited = [row for row in knowledge.get("research", {}).get("impact", []) if row["state"] == "edit"]
    if not edited:
        return set()
    articles = {article["id"]: article["title"] for article in knowledge["articles"]}
    by_origin: dict[tuple[str, str | None], list[Entry]] = {}
    for item in references.values():
        by_origin.setdefault((item["parent_id"], canonical(item["url"])), []).append(item)
    selected = set()
    for row in (dict(item, **target) for item in edited for target in item.get("targets", [{}])):
        identifier = row["report"]
        source = canonical(row["official"]["url"])
        originals = by_origin.get((identifier, source), [])
        if identifier not in reports or not originals:
            continue
        article_path = "/knowledge/" + row["article"]
        if chapter := row.get("chapter"):
            article_path += "?" + urlencode({"chapter": chapter})
        links = [
            {
                "path": article_path,
                "title": articles[row["article"]],
                "group": "知识修订 · 日报观察",
                "revision": knowledge["edition"],
            }
        ]
        if path := row.get("directory_path"):
            links.append(
                {
                    "path": path,
                    "title": row["title"],
                    "group": "目录研究 · 日报观察",
                    "revision": knowledge["edition"],
                }
            )
        for item in (reports[identifier], *originals):
            existing = item.setdefault("atlas_links", [])
            updated = {link["path"]: link for link in links}
            existing[:] = [old for old in existing if old["path"] not in updated] + links
        selected.add(identifier)
    return selected


def build_index(root: Path, c: sqlite3.Connection, atlas: dict[str, Any], *, frozen: bool = False) -> Entry:
    reports, references = archive_entries(c)
    by_url, by_doc = assessment_entries(c)
    official = evidence_entries(root, c, reports, by_doc)
    curated = curated_entries(atlas, by_url)
    activity = atlas.get("activity")
    activity_reports: set[str] = set()
    if activity:
        activity_reports.update(activity["batch_report_ids"])
        activity_reports.update(activity.get("earlier_report_ids", []))
        for node in activity["items"]:
            identifier = node["report_id"]
            activity_reports.add(identifier)
            record = reports[identifier]
            record.setdefault("atlas_links", []).append(
                {"path": node["atlas_path"], "title": node["title"], "group": node["group"], "revision": None}
            )
            for topic in (node["title"], node["english"], node["association"], node["group"]):
                if topic not in record["topics"]:
                    record["topics"].append(topic)
        for node in activity.get("historical", []):
            url = source_url(node["sources"][0]["url"])
            assert url is not None
            record = curated[f"curated-{node['reference_edition']}-{digest(url)[:20]}"]
            record["atlas_links"].append(
                {
                    "path": node["atlas_path"],
                    "title": node["title"],
                    "group": "史料待审",
                    "revision": activity["edition"],
                }
            )
            for topic in (node["title"], node["english"], node["status"]):
                if topic not in record["topics"]:
                    record["topics"].append(topic)
    product_history = atlas.get("product_history")
    if product_history:
        for node in product_history["items"]:
            identifier = node.get("report_id")
            if identifier not in reports:
                continue
            activity_reports.add(identifier)
            record = reports[identifier]
            record.setdefault("atlas_links", []).append(
                {
                    "path": node["atlas_path"],
                    "title": node["title"],
                    "group": "产品演化 · 日报观察",
                    "revision": product_history["edition"],
                }
            )
            for topic in (node["english"], node["organization"], "产品演化"):
                if topic not in record["topics"]:
                    record["topics"].append(topic)
    version = research_version(atlas.get("knowledge", {}).get("edition", ""))
    if version:
        activity_reports.update(connect_research_reports(reports, references, curated))
    if version in RESEARCH_EDITIONS[RESEARCH_EDITIONS.index("27d") :]:
        activity_reports.update(connect_model_discoveries(atlas, reports, references))
    if version in RESEARCH_EDITIONS[RESEARCH_EDITIONS.index("27e") :]:
        activity_reports.update(connect_product_discoveries(atlas, reports, references))
    if version in RESEARCH_EDITIONS[RESEARCH_EDITIONS.index("28") :]:
        activity_reports.update(connect_knowledge_impact(atlas["knowledge"], reports, references))
    issues = archived_issue_entries(reports) if version and version != "25" else []
    if frozen:
        selected = (
            activity_reports
            | set(list(reports)[:RECENT_REPORTS])
            | {key for key, row in reports.items() if row.get("event_links")}
        )
        reports = {key: row for key, row in reports.items() if key in selected}
        references = {key: row for key, row in references.items() if row["parent_id"] in selected}
    for row in references.values():
        assessment = by_url.get(row["url"])
        if assessment:
            row["access"] = assessment_access(assessment)
            row["publisher"] = public_text(assessment.get("publisher"))
            row["dates"].extend(dates(date_field("observation", row["access"]["at"])))
            row["resolved_url"] = source_url(assessment.get("final_url"))
    items = [*curated.values(), *official.values(), *issues, *reports.values(), *references.values()]
    fingerprint = [activity["edition"], items] if activity else items
    revision = digest(json.dumps(fingerprint, ensure_ascii=False, separators=(",", ":")))
    return {
        "index_version": INDEX_VERSION,
        "index_revision": revision,
        "view": "frozen_source_index" if frozen else "current_source_index",
        "items": items,
        **({"activity_edition": activity["edition"]} if activity else {}),
        **({"product_history_edition": product_history["edition"]} if product_history else {}),
    }


class CurrentSourceIndex:
    """Reuse a read-only index while the archive and its pinned atlas are current."""

    def __init__(self, root: Path, atlas: Entry | None):
        self.root = root
        self.atlas = atlas
        self.lock = Lock()
        self.observer: sqlite3.Connection | None = None
        self.identity: tuple[int, int] | None = None
        self.version: int | None = None
        self.index: Entry | None = None

    def close(self) -> None:
        if self.observer is not None:
            self.observer.close()
            self.observer = None
        self.version = None
        self.index = None

    def read(self) -> Entry:
        with self.lock:
            db = self.root / "atlas.sqlite3"
            stat = db.stat()
            identity = stat.st_dev, stat.st_ino
            if self.observer is None or self.identity != identity:
                self.close()
                self.observer = sqlite3.connect(
                    db.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False
                )
                self.identity = identity
            version = self.observer.execute("PRAGMA data_version").fetchone()[0]
            if self.index is None or version != self.version:
                with closing(connection(self.root)) as archive:
                    atlas = self.atlas if self.atlas is not None else load_atlas(model_semantic_quality=True)
                    index = build_index(self.root, archive, atlas)
                self.index, self.version = index, version
            return self.index


def normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().lower()


def archived_issue_entries(reports: dict[str, Entry]) -> list[Entry]:
    """Add an issue search result while keeping article and source identities intact."""
    issues: dict[str, Entry] = {}
    for report in reports.values():
        issue = report["issue_id"]
        if issue in issues and issues[issue]["archive_source"] == "official":
            continue
        dates = [time for time in report["dates"] if time["role"] == "issue"]
        if not dates:
            continue
        day = dates[0]["start"]
        official = report["archive_source"] == "official"
        issues[issue] = {
            **report,
            "id": f"archived-issue-{issue}",
            "title": f"橘鸦 AI 早报 · {day}",
            "category": "已归档日报",
            "url": f"https://daily.juya.uk/issues/{day}/" if official else report["url"],
            "canonical_url": f"https://daily.juya.uk/issues/{day}/" if official else report["canonical_url"],
            "topics": ["JUYA 早报", "日报", day],
            "event_links": [],
            "atlas_links": [],
        }
    return list(issues.values())


def matches(row: Entry, f: SourceFilters, q: str, source: str) -> bool:
    return (
        (not f.kind or row["kind"] == f.kind)
        and (f.include_issues or not row["id"].startswith("archived-issue-"))
        and (
            not q
            or q
            in normalized(
                "\n".join(
                    [
                        row["title"],
                        row["category"],
                        row.get("excerpt", ""),
                        row["publisher"],
                        row["host"],
                        *(link["title"] for link in row.get("atlas_links", [])),
                        *row["topics"],
                    ]
                )
            )
        )
        and (not source or source in normalized("\n".join(row[k] for k in ("publisher", "archive", "host"))))
        and (
            not (f.start_date or f.end_date)
            or any(
                t["role"] == f.date_role
                and (not f.start_date or t["end"] >= f.start_date)
                and (not f.end_date or t["start"] <= f.end_date)
                for t in row["dates"]
            )
        )
    )


def source_sort_date(row: Entry, role: str) -> str:
    dates = row["dates"]
    roles = (
        [role]
        if role != "document"
        else (
            ["issue", "document"] if row["kind"] == "report" else ["document", "issue", "node", "observation"]
        )
    )
    for key in roles:
        latest = max(
            (t["start"] for t in dates if t["role"] == key and t["precision"] != "unknown"), default=""
        )
        if latest:
            return latest
    return ""


def source_page(index: Entry, f: SourceFilters) -> Entry:
    q, source = normalized(f.q), normalized(f.source)
    rows = [row for row in index["items"] if matches(row, f, q, source)]
    rows.sort(key=lambda row: source_sort_date(row, f.date_role), reverse=True)
    return {
        **index,
        "items": rows[f.offset : f.offset + f.limit],
        "total": len(rows),
        "offset": f.offset,
        "limit": f.limit,
        "indexed": len(index["items"]),
    }


def source_detail(index: Entry, identifier: str) -> Entry:
    row = next((item for item in index["items"] if item["id"] == identifier), None)
    if row is None:
        raise LookupError("Source index entry not found")
    parents = set(row.get("parents", [])) | {row.get("parent_id")}
    related = []
    for other in index["items"]:
        if other["id"] != identifier and (
            other["id"] in parents
            or other.get("parent_id") == identifier
            or identifier in other.get("parents", [])
            or (
                row["canonical_url"]
                and row["kind"] != "report"
                and other["kind"] != "report"
                and row["canonical_url"] == other["canonical_url"]
            )
        ):
            related.append({k: other[k] for k in ("id", "title", "kind", "version")})
    return {"item": row, "related": related, "index_revision": index["index_revision"], "view": index["view"]}
