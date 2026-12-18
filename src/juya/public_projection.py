"""Whitelist projection of a paired frozen release for separate public review."""

import html
import re
from collections import defaultdict
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from juya.atlas_delivery import Entry
from juya.remote_content import archived_label, legacy_fork_url

PRIVATE = re.compile(
    r"""(?i)(?:\b[a-z]:[\\/]+(?:Users|PyCharmProjects|JUYA-Data)(?:[\\/]+|$)|"""
    r"""file:(?:/{2,}|[a-z]:)|(?:^|[\s"'<>])/(?:home|Users|mnt/[a-z])/|"""
    r"""(?:sk-(?:proj-)?[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"""
    r"""github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16}|-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----)|"""
    r"""\b(?:api[_-]?key|access[_-]?token|authorization|password)\s*[:=]\s*["']?[A-Za-z0-9_./+-]{10,}|"""
    r"""JUYA_PRIVATE_(?:CREDENTIAL|EXCERPT|REVIEWER)|ahwangzhengyu1997@|ZhengyuWang42/guanbian|"""
    r"""raw\.githubusercontent\.com/Baldman-JYH/juya-ai-daily|"""
    r"""github\.com/Baldman-JYH/juya-ai-daily|<script|sourceMappingURL\s*=)"""
)
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}\Z")
BLOCKED = {
    "reviewer",
    "actor",
    "quote",
    "date_quote",
    "excerpt",
    "news_excerpt",
    "controlled_excerpt",
    "raw",
    "raw_path",
    "body",
    "full_text",
    "html",
    "password",
    "token",
    "api_key",
}


def denied_text(crosswalk: Entry) -> re.Pattern[str]:
    excerpts = {row["original"] for row in crosswalk["quotes"]} - {"Kimi Code"}
    plaintext = {html.unescape(re.sub(r"<[^>]+>", "", word)) for word in excerpts if "<code" in word}
    forbidden = (excerpts | plaintext | {row["title"] for row in crosswalk["titles"].values()}) - {""}
    keys = sorted(forbidden, key=lambda term: (-len(term), term))
    return re.compile("|".join(re.escape(term) for term in keys))


def inspect_text(value: str, denied: re.Pattern[str], *, markup: bool = False) -> None:
    # The HTML entry point itself needs script tags. Data values and other assets do not.
    text = re.sub(r"<script\b", "<entry", value, flags=re.IGNORECASE) if markup else value
    after = html.unescape(unquote(text))
    if any(PRIVATE.search(candidate) or denied.search(candidate) for candidate in (text, after)):
        raise ValueError("Restricted text in public asset")


def inspect_tree(value: Any, denied: re.Pattern[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower() in BLOCKED:
                raise ValueError("Restricted field in public asset")
            inspect_text(key, denied)
            inspect_tree(item, denied)
    elif isinstance(value, list):
        for item in value:
            inspect_tree(item, denied)
    elif isinstance(value, str):
        inspect_text(value, denied)


def fields(row: Entry, names: str) -> Entry:
    """Select scalars only. Nested values always have their own projection."""
    return {
        name: row[name]
        for name in names.split()
        if name in row and (row[name] is None or type(row[name]) in (str, int, bool, float))
    }


def strings(value: Any) -> list[str]:
    return [item for item in value if type(item) is str] if isinstance(value, list) else []


def timing(value: Any) -> Entry | None:
    return fields(value, "value precision role basis lower upper") if isinstance(value, dict) else None


def ids(rows: list[Entry], key: str = "id") -> set[str]:
    result = {row[key] for row in rows}
    if len(result) != len(rows) or any(not ID.fullmatch(key_value) for key_value in result):
        raise ValueError("Invalid or duplicate public record identity")
    return result


def positions(values: Any, size: int) -> list[int]:
    if (
        not isinstance(values, list)
        or any(type(i) is not int or not 0 <= i < size for i in values)
        or sorted(set(values)) != values
    ):
        raise ValueError("Invalid public reading block positions")
    return values


def teaching_diagram(row: Entry) -> Entry:
    def tuples(name: str, types: tuple[type, ...]) -> list[list[Any]]:
        values = row[name]
        if (
            not isinstance(values, list)
            or not values
            or any(
                not isinstance(value, list)
                or len(value) != len(types)
                or any(type(item) is not expected for item, expected in zip(value, types, strict=True))
                for value in values
            )
        ):
            raise ValueError("Invalid public teaching diagram data")
        return values

    result = fields(row, "title caption")
    if "nodes" in row:
        result.update(
            nodes=tuples("nodes", (int, int, str, str, str)), edges=tuples("edges", (int, int, str))
        )
        limit, links = len(result["nodes"]), result["edges"]
    else:
        result.update(participants=strings(row["participants"]), messages=tuples("messages", (int, int, str)))
        limit, links = len(result["participants"]), result["messages"]
    if any(not (0 <= start < limit and 0 <= end < limit) for start, end, _ in links):
        raise ValueError("Invalid teaching diagram relationship")
    return result


class Projection:
    def __init__(self, snapshot: Entry, policy: Entry, denied: re.Pattern[str]) -> None:
        self.snapshot = snapshot
        self.policy = policy
        self.denied = denied
        self.index: dict[str, Entry] = {}
        self.by_url: dict[str, list[Entry]] = defaultdict(list)
        self.event_sources: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.source_routes: dict[str, dict[str, Entry]] = defaultdict(dict)
        self.excluded: dict[str, list[Entry]] = defaultdict(list)
        self.article_ids: set[str] = set()
        self.article_chapters: dict[str, set[str]] = {}
        self.review: Entry = policy.get("content_review", {})
        self.frozen_sources: dict[str, Entry] = {}
        self.issues: dict[str, Entry] = {}
        self.diagrams: dict[str, Entry] = {}

    def omit(self, collection: str, identity: str, reason: str) -> None:
        self.excluded[collection].append({"id": identity, "reason": reason})

    def public_url(self, value: Any) -> str | None:
        from juya.profile_projection import reviewed_url

        value = reviewed_url(self.policy, value)
        if not isinstance(value, str) or not value.isascii() or re.search(r"[\s\\\x00-\x1f]", value):
            return None
        try:
            url = urlsplit(value)
        except ValueError:
            return None
        if (
            url.scheme != "https"
            or url.netloc not in self.policy["source_hosts"]
            or url.query
            or url.username
            or re.search(r"(?i)%2e|%2f|%5c|%25", url.path)
            or any(part in (".", "..") for part in unquote(url.path).split("/"))
        ):
            return None
        if url.hostname in {"github.com", "huggingface.co"} and re.search(
            r"(?i)/(?:raw|resolve|download|datasets|spaces)(?:/|$)", url.path
        ):
            return None
        result = urlunsplit((url.scheme, url.netloc, url.path or "/", "", ""))
        if legacy_fork_url(result):
            return None
        try:
            inspect_text(result, self.denied)
        except ValueError:
            return None
        return result

    def sources(self, index: Entry) -> None:
        ids(index["items"])
        requested_refs = set(self.review.get("reference_ids", []))
        for row in sorted(index["items"], key=lambda item: item["id"]):
            kind = row["kind"]
            identifier = row["id"]
            if self.review:
                self.frozen_sources[identifier] = row
            access = row.get("access", {})
            url = self.public_url(row.get("canonical_url") or row.get("url"))
            host = urlsplit(url).netloc if url else ""
            reason = None
            if kind not in {"official", "curated", "report"} and not (
                kind == "reference" and identifier in requested_refs
            ):
                reason = "unreviewed reference or private source class"
            elif kind == "report" and not row["id"].startswith("archived-issue-"):
                reason = "individual report text or legacy fork title excluded"
            elif not url or (kind == "report" and host != "daily.juya.uk"):
                reason = "URL outside the permitted link scope"
            elif access.get("state") != "observed":
                reason = "no successful observation in the frozen index"
            if reason or not url:
                self.omit("sources", row["id"], reason or "unresolved URL")
                continue
            dates = [fields(date, "role value precision label start end") for date in row["dates"]]
            label = self.policy["source_hosts"][host]
            document = next((date["value"] for date in dates if date["role"] in {"document", "issue"}), "")
            label += f" · {document}" if document else ""
            # Standard link labels avoid republishing publisher titles or report text.
            record = {
                "id": row["id"],
                "kind": kind,
                "title": label,
                "url": url,
                "canonical_url": url,
                "host": host,
                "version": "link-v1",
                "publisher": self.policy["source_hosts"][host],
                "archive": "",
                "category": "来源链接",
                "topics": [],
                "dates": dates,
                "storage": "link_only",
                "access": {"state": "observed", "at": access.get("at"), "note": "", "last_success": None},
            }
            self.index[row["id"]] = record
            self.by_url[url].append(record)
            if (
                self.review
                and kind == "report"
                and row.get("archive_source") == "official"
                and row.get("issue_id")
                and re.fullmatch(r"https://daily\.juya\.uk/issues/\d{4}-\d\d-\d\d/", url)
            ):
                self.issues[row["issue_id"]] = record
            for ref in row.get("event_links", []):
                self.event_sources[ref["event_id"], ref["evidence_id"]].add(row["id"])
        if requested_refs - self.index.keys():
            raise ValueError("A reviewed source reference does not meet the frozen link scope")

    def official_issue(self, report: Any) -> Entry:
        row = self.frozen_sources.get(report, {}) if isinstance(report, str) else {}
        issue = self.issues.get(row.get("issue_id", ""), {})
        if (
            row.get("kind") != "report"
            or row.get("archive_source") != "official"
            or row.get("access", {}).get("state") != "observed"
        ):
            return {}
        dates = {item["value"] for item in row.get("dates", []) if item["role"] == "issue"}
        return (
            issue
            if any(item["role"] == "issue" and item["value"] in dates for item in issue.get("dates", []))
            else {}
        )

    def references(self, values: list[Entry], route: str = "", title: str = "") -> list[Entry]:
        chosen: dict[str, Entry] = {}
        for source in values:
            for url in (source.get("url"), source.get("canonical_url")):
                safe = self.public_url(url)
                if not safe or safe not in self.by_url:
                    continue
                row = self.by_url[safe][0]
                key = source.get("key")
                result = {
                    "key": key if isinstance(key, str) and ID.fullmatch(key) else row["id"],
                    "url": safe,
                    "kind": "来源链接",
                    "display_title": row["title"],
                    "publisher": row["publisher"],
                }
                chosen.setdefault(safe, result)
                if route:
                    self.source_routes[row["id"]][route] = {
                        "path": route,
                        "title": title,
                        "group": "观变",
                        "revision": None,
                    }
        return list(chosen.values())

    def reading_block(self, block: Entry, allowed_diagrams: Entry) -> Entry:
        kind = block["type"]
        if kind in {"paragraph", "heading", "formula", "code"}:
            return fields(block, "type text label" if kind == "code" else "type text")
        if kind == "figure" and block["id"] in self.review["diagram_ids"] and block["id"] in allowed_diagrams:
            self.diagrams[block["id"]] = teaching_diagram(allowed_diagrams[block["id"]])
            return fields(block, "type id")
        if kind == "table":
            values = block["rows"]
            if (
                not isinstance(values, list)
                or not values
                or not isinstance(values[0], list)
                or not values[0]
                or any(
                    not isinstance(row, list)
                    or len(row) != len(values[0])
                    or any(type(cell) is not str for cell in row)
                    for row in values
                )
            ):
                raise ValueError("Invalid public teaching table")
            return {"type": kind, "rows": values}
        raise ValueError("Unreviewed public reading block kind")

    def detailed_reading(self, article: Entry, row: Entry, scope: Entry, diagrams: Entry) -> None:
        if not article["sources"]:
            raise ValueError("Public reading needs a traceable source")
        paragraphs = row["paragraphs"]
        article["paragraphs"] = [paragraphs[i] for i in positions(scope["paragraphs"], len(paragraphs))]
        depth = row.get("depth", {})
        chapters = []
        source_keys = {ref["key"] for ref in article["sources"]}
        seen = set()
        for chapter in depth.get("chapters", []):
            identifier = chapter.get("id")
            if identifier in scope["chapters"]:
                seen.add(identifier)
                blocks = chapter["blocks"]
                selected = [
                    self.reading_block(blocks[i], diagrams)
                    for i in positions(scope["chapters"][identifier], len(blocks))
                ]
                if selected:
                    citations = [key for key in chapter["citations"] if key in source_keys]
                    if chapter["citations"] and not citations:
                        raise ValueError("Public chapter has no eligible section citation")
                    chapters.append(
                        {**fields(chapter, "id title"), "citations": citations, "blocks": selected}
                    )
        if seen != set(scope["chapters"]) or scope["lead"] and "lead" not in depth:
            raise ValueError("Public reading scope does not match frozen chapters")
        if chapters:
            article["depth"] = {
                "level": depth["level"],
                "lead": depth["lead"] if scope["lead"] else "",
                "prerequisites": [],
                "chapters": chapters,
            }
            self.article_chapters[row["id"]] = {chapter["id"] for chapter in chapters}

    def articles(self, rows: list[Entry], diagrams: Entry | None = None) -> list[Entry]:
        self.article_ids = ids(rows)
        review_text = set(self.policy["reading_articles"])
        detailed = self.review.get("readings", {})
        exclusions = self.review.get("excluded_article_source_keys", {})
        if not (review_text | set(detailed) | set(exclusions)) <= self.article_ids:
            raise ValueError("Unknown policy reading article")
        result = []
        for row in rows:
            identifier = row["id"]
            sources = row["sources"]
            excluded = set(exclusions.get(identifier, []))
            if excluded:
                if excluded - {ref.get("key") for ref in sources}:
                    raise ValueError("Public article source exclusion does not match frozen sources")
                sources = [ref for ref in sources if ref.get("key") not in excluded]
                for key in sorted(excluded):
                    self.omit("article_sources", f"{identifier}/{key}", "article source scope mismatch")
            source = self.references(sources, f"/knowledge/{identifier}", row["title"])
            article = {
                **fields(row, "id kind target title english domain organization period"),
                "time": timing(row.get("time")),
                "sources": source,
                "external": [],
                "paragraphs": strings(row["paragraphs"]) if identifier in review_text else [],
                "relations": [],
                "family_tracks": strings(row.get("family_tracks")),
            }
            if identifier in detailed:
                self.detailed_reading(article, row, detailed[identifier], diagrams or {})
            elif identifier in review_text and (depth := row.get("depth")):
                chapters = []
                for chapter in depth["chapters"]:
                    blocks = [
                        fields(block, "type text")
                        for block in chapter["blocks"]
                        if block["type"] in {"paragraph", "heading"}
                    ]
                    if blocks:
                        chapters.append({**fields(chapter, "id title"), "citations": [], "blocks": blocks})
                article["depth"] = {**fields(depth, "level lead"), "prerequisites": [], "chapters": chapters}
                self.article_chapters[identifier] = {chapter["id"] for chapter in chapters if "id" in chapter}
            if identifier not in review_text and identifier not in detailed:
                self.omit(
                    "article_text", identifier, "body and complex blocks await individual public review"
                )
            result.append(article)
        by_target = {(row["kind"], row["target"]): row["id"] for row in result}
        for original, public in zip(rows, result, strict=True):
            public["relations"] = [
                fields(rel, "kind target type")
                for rel in original["relations"]
                if (rel["kind"], rel["target"]) in by_target
            ]
        return result

    def node(self, row: Entry, route: str = "", *, report: bool = False) -> Entry:
        result = {
            **fields(
                row, "id track kind title english organization label status concept importance model_category"
            ),
            "summary": "",
            "action": "",
            "time": timing(row.get("time")),
            "sources": self.references(row.get("sources", []), route, row["title"]),
            "modalities": strings(row.get("modalities")),
            "scenarios": [],
        }
        if "model" in row:
            result["model"] = {
                **fields(
                    row["model"],
                    "role series version primary generation canonical_id base_model_id parent_id",
                ),
                "aliases": strings(row["model"].get("aliases")),
            }
        if "product" in row:
            result["product"] = fields(row["product"], "product_id role primary")
        if report:
            result.update(
                title="日报观察 · " + (result["time"] or {}).get("value", ""), english="", label=None
            )
        return result

    @staticmethod
    def track(row: Entry) -> Entry:
        return fields(row, "id kind label organization category")

    def collection(self, input_data: Entry, domain: str, *, other: set[str] | None = None) -> Entry:
        keys = ids(input_data["items"])
        all_ids = keys | (other or set())
        links = [
            {
                **fields(row, "id from to type"),
                "basis": "",
                "sources": self.references(row.get("sources", [])),
            }
            for row in input_data.get("relations", [])
            if row["from"] in all_ids and row["to"] in all_ids
        ]
        return {
            "edition": "public-v1",
            "tracks": [self.track(row) for row in input_data["tracks"]],
            "items": [
                self.node(row, f"/models?node={row['id']}" if domain == "models" else "")
                for row in input_data["items"]
            ],
            "relations": links,
        }

    def engineering(self, data: Entry) -> Entry:
        concepts = [
            {
                **fields(row, "id track kind title english row column status importance"),
                "summary": "",
                "sources": self.references(row.get("sources", [])),
            }
            for row in data["concepts"]
        ]
        observation_ids = {row["id"] for row in data["observations"] + data.get("timeline", [])}
        concept_ids = {row["id"] for row in concepts}
        return {
            "edition": "public-v1",
            "tracks": [self.track(row) for row in data["tracks"]],
            "concepts": concepts,
            "observations": [self.node(row) for row in data["observations"]],
            "timeline": [self.node(row) for row in data.get("timeline", [])],
            "relations": [
                {**fields(row, "id from to type observation"), "basis": ""}
                for row in data["relations"]
                if row["from"] in concept_ids
                and row["to"] in concept_ids
                and row.get("observation") in observation_ids
            ],
        }

    def history(self, data: Entry) -> Entry:
        history_ids = ids(data["items"], "milestone_id")
        directions = data["directions"]
        return {
            "edition": "public-v1",
            "range": fields(data["range"], "start end"),
            "phases": [fields(row, "id range title start end color") for row in data["phases"]],
            "directions": {
                "order": strings(directions["order"]),
                "legacy_ids": strings(directions["legacy_ids"]),
                "assignments": {
                    key: value
                    for key, value in directions["assignments"].items()
                    if key in history_ids and value in directions["order"]
                },
            },
            "items": [
                {
                    **fields(
                        row, "milestone_id title short_label phase category fact_status editorial_status"
                    ),
                    "time": timing(row["time"]),
                    "regions": strings(row["regions"]),
                    "participants": [],
                    "fact": "",
                    "significance": "",
                    "limitations": "",
                    "curation": fields(row["curation"], "level"),
                    "sources": self.references(row["sources"]),
                    "related": [
                        fields(rel, "milestone_id kind")
                        for rel in row["related"]
                        if rel["milestone_id"] in history_ids
                    ],
                }
                for row in data["items"]
            ],
        }

    def model_knowledge(self, data: Entry, model_ids: set[str]) -> Entry:
        families = {
            key: {
                **fields(row, "id organization title"),
                "aliases": strings(row.get("aliases")),
                "summary": "",
                "sources": self.references(row.get("sources", [])),
            }
            for key, row in data["families"].items()
        }
        generations = {
            key: {
                **fields(row, "anchor organization title track"),
                "summary": "",
                "sources": self.references(row.get("sources", [])),
            }
            for key, row in data["generations"].items()
            if row["anchor"] in model_ids and row["track"] in families
        }
        return {
            "families": families,
            "generations": generations,
            "linked_nodes": {
                key: fields(row, "track generation role")
                for key, row in data["linked_nodes"].items()
                if key in model_ids and row.get("track") in families and row.get("generation") in generations
            },
        }

    @staticmethod
    def organizations(rows: Entry) -> Entry:
        return {
            key: {
                **fields(row, "id name type region priority first_cohort"),
                "aliases": strings(row.get("aliases")),
            }
            for key, row in rows.items()
        }

    def product_history(self, data: Entry, legacy: set[str]) -> Entry:
        products = {
            key: {
                **fields(row, "anchor category family id kind name organization state track"),
                "time": timing(row.get("time")),
                "summary": "",
                "scope": "",
                "aliases": strings(row["aliases"]),
                "sources": self.references(row["sources"], f"/products/{key}", row["name"]),
            }
            for key, row in data["products"].items()
        }
        updates = []
        for row in data["items"]:
            product = row["product"]["product_id"]
            if row.get("report_id") or product not in products:
                if (
                    self.review
                    and product in products
                    and row.get("status") == "报道线索"
                    and (row.get("time") or {}).get("role") == "日报期日"
                ):
                    issue = self.official_issue(row["report_id"])
                    refs = [*row["sources"], *([issue] if issue else [])]
                    # Existing source backlink code also sees this label. Never pass the report headline.
                    title = archived_label(
                        row["id"],
                        row["time"]["value"],
                        products[product]["name"],
                        row["product"].get("report_category", ""),
                    )
                    converted = self.node(
                        {**row, "title": title, "label": title, "english": "", "sources": refs},
                        f"/products?content=report&level=materials&product={product}&node={row['id']}",
                    )
                    if converted["sources"]:
                        converted["report_id"] = (
                            issue.get("id") or self.by_url[converted["sources"][0]["url"]][0]["id"]
                        )
                        updates.append(converted)
                        continue
                self.omit(
                    "product_updates", row["id"], "report-derived text or missing public product identity"
                )
                continue
            updates.append(self.node(row, f"/products/{product}?tab=updates&update={row['id']}"))
        return {
            "edition": "public-v1",
            "as_of": data["as_of"],
            "products": products,
            "items": updates,
            "tracks": [self.track(row) for row in data["tracks"]],
            "organizations": self.organizations(data["organizations"]),
            "families": {key: fields(row, "id title organization") for key, row in data["families"].items()},
            "legacy_tracks": {
                key: value
                for key, value in data["legacy_tracks"].items()
                if value in products or value in {row["id"] for row in data["tracks"]}
            },
            "linked_nodes": {
                key: fields(row, "product_id track")
                for key, row in data["linked_nodes"].items()
                if key in legacy and row["product_id"] in products
            },
            "roles": fields(
                data["roles"],
                "channel feature launch legacy log migration model observation "
                "operator plan preview product release rename report research retirement service",
            ),
            "gaps": {},
            "official_links": {},
            "pending": [],
            "daily_associations": [],
        }

    def research(self, data: Entry) -> Entry:
        groups = [
            {**fields(row, "id article title"), "path": f"/knowledge/{row['article']}", "summary": ""}
            for row in data["groups"]
            if row["article"] in self.article_ids
        ]
        paths = [
            {
                **fields(row, "id group title level"),
                "question": "",
                "steps": [
                    {**fields(step, "article role"), "note": ""}
                    for step in row["steps"]
                    if step["article"] in self.article_ids
                ],
            }
            for row in data["paths"]
            if row["group"] in {group["id"] for group in groups}
        ]
        impact = []
        for row in data["impact"]:
            identifier = row.get("article")
            if row["state"] not in {"edit", "existing"} or identifier not in self.article_ids:
                self.omit(
                    "knowledge_impact", row["report"], "internal disposition or no public reading target"
                )
                continue
            links = [
                candidate
                for candidate in (row.get("official"), {"url": row.get("source_url")})
                if isinstance(candidate, dict)
            ]
            refs = self.references(links)
            linked = row["report"] if row["report"] in self.index else None
            if not linked and refs:
                linked = self.by_url[refs[0]["url"]][0]["id"]
            if not linked and self.review:
                linked = self.official_issue(row["report"]).get("id")
            if not linked:
                self.omit("knowledge_impact", row["report"], "no eligible public trace link")
                continue
            fact = {**fields(row, "article issue_date state"), "report": linked}
            if row.get("chapter") in self.article_chapters.get(identifier, set()):
                fact["chapter"] = row["chapter"]
            if refs:
                fact["official"] = refs[0]
            impact.append({**fact, "title": "资料影响 · " + row["issue_date"], "note": "", "action": ""})
        return {"groups": groups, "paths": paths, "terms": [], "revisions": [], "impact": impact}

    def activity(self, data: Entry) -> Entry:
        def items(rows: list[Entry]) -> list[Entry]:
            result = []
            for row in rows:
                issue = self.official_issue(row.get("report_id")) if self.review else {}
                projected = {**row, "sources": [*row["sources"], issue]} if issue else row
                entry = self.node(projected, report=bool(row.get("report_id")))
                if self.review and issue:
                    entry["label"] = row.get("organization", "") or entry["title"]
                if not entry["sources"]:
                    self.omit("activity", row["id"], "report-only record without a permitted source link")
                    continue
                identity = fields(row, "collection category group")
                if row.get("report_id"):
                    identity["report_id"] = (
                        issue.get("id") or self.by_url[entry["sources"][0]["url"]][0]["id"]
                    )
                result.append({**entry, **identity})
            return result

        return {
            "edition": "public-v1",
            **fields(data, "start_date end_date"),
            "items": items(data["items"]),
            "historical": items(data["historical"]),
            "tracks": {
                key: [self.track(row) for row in data["tracks"].get(key, [])]
                for key in ("models", "products", "engineering")
            },
        }

    def ledger(self) -> Entry:
        contexts = []
        for context in self.snapshot["contexts"]:
            key = "|".join(
                context.get(part, "") or "" for part in ("valid_at", "knowledge_mode", "recorded_at")
            )
            response = self.snapshot["responses"][key]["events"]
            rows = []
            for row in response["items"]:
                assertions = []
                for item in row["assertions"]:
                    source_ids = sorted(
                        {
                            source
                            for evidence in item["evidence_ids"]
                            for source in self.event_sources.get((row["id"], evidence), set())
                        }
                    )
                    if source_ids:
                        assertions.append(
                            {
                                **fields(item, "status"),
                                "valid_from": timing(item.get("valid_from")),
                                "known_from": timing(item.get("known_from")),
                                "source_ids": source_ids,
                            }
                        )
                if not assertions:
                    self.omit("ledger", row["id"], "no public source for eligible frozen assertions")
                    continue
                rows.append(
                    {
                        **fields(row, "id title type"),
                        "statuses": sorted({item["status"] for item in assertions}),
                        "times": assertions,
                        "source_ids": sorted(
                            {value for assertion in assertions for value in assertion["source_ids"]}
                        ),
                    }
                )
            contexts.append(
                {
                    **fields(context, "valid_at knowledge_mode recorded_at"),
                    **fields(response["query_time_context"], "knowledge_cutoff recorded_cutoff valid_cutoff"),
                    "items": rows,
                }
            )
        return {"contexts": contexts}

    def navigation(self, articles: list[Entry], models: list[Entry], updates: list[Entry]) -> None:
        """Resolve reviewed links against projected objects only, never copy arbitrary routes."""
        selected = self.policy.get("navigation_nodes", [])
        if not selected:
            return
        atlas = self.snapshot["atlas"]
        originals = {
            row["id"]: row
            for group in (atlas["history_preview"]["models"], atlas["product_history"])
            for row in group["items"]
        }
        targets = {row["id"]: row for row in models + updates}
        if (
            not isinstance(selected, list)
            or len(set(selected)) != len(selected)
            or any(key not in originals or key not in targets for key in selected)
        ):
            raise ValueError("Unknown or duplicate navigation target")
        chapters = {
            "/knowledge/" + row["id"] + "?chapter=" + chapter["id"]: chapter
            for row in articles
            for chapter in row.get("depth", {}).get("chapters", [])
        }
        paths = {"/knowledge/" + row["id"] for row in articles} | set(chapters)
        for key in selected:
            source, target = originals[key], targets[key]
            links = source["research_links"]
            if not target["sources"] or not links or any(path not in paths for path in links):
                raise ValueError("Unresolved public research link")
            target["research_links"] = list(links)
            if "model" in target:
                for path in links:
                    if path in chapters:
                        chapters[path].setdefault("model_nodes", []).append(key)
            else:
                refs = []
                for ref in source["product"]["refs"]:
                    model = targets.get(ref["id"], {})
                    if ref["kind"] != "model" or ref["id"] not in selected or "model" not in model:
                        raise ValueError("Unresolved product model reference")
                    refs.append(dict(kind="model", id=model["id"], title=model["title"], label="关联型号"))
                target["product"]["refs"] = refs

    def atlas(self) -> Entry:
        atlas = self.snapshot["atlas"]
        history = self.history(atlas["history"])
        preview = atlas["history_preview"]
        models = self.collection(atlas["models"], "models", other=ids(preview["models"]["items"]))
        model_preview = self.collection(preview["models"], "models", other=ids(models["items"]))
        model_ids = ids(models["items"]) | ids(model_preview["items"])
        for row in models["items"] + model_preview["items"]:
            if model := row.get("model"):
                for key in ("canonical_id", "parent_id", "base_model_id"):
                    if key in model and model[key] not in model_ids:
                        del model[key]
        scope = self.model_knowledge(preview["model_knowledge"], model_ids)
        products = self.collection(atlas["products"], "products")
        product_preview = self.collection(preview["products"], "products")
        product_history = self.product_history(
            atlas["product_history"], ids(products["items"]) | ids(product_preview["items"])
        )
        knowledge = atlas["knowledge"]
        articles = self.articles(knowledge["articles"], knowledge["diagrams"])
        if "profile_review" in self.policy:
            from juya.profile_projection import project_profiles

            project_profiles(self, model_preview["items"], product_history, articles, scope)
        self.navigation(articles, model_preview["items"], product_history["items"])
        research = self.research(knowledge["research"])
        presentation = atlas["presentation"]
        active = {
            "history": ids(history["items"], "milestone_id")
            | {r["target"] for r in articles if r["kind"] == "history"},
            "technology": ids(atlas["engineering"]["concepts"]) | ids(preview["engineering"]["timeline"]),
            "model": model_ids,
            "product": ids(product_history["items"]) | ids(products["items"]),
        }
        return {
            "history": history,
            "history_titles": {},
            "engineering": self.engineering(atlas["engineering"]),
            "models": models,
            "products": products,
            "presentation": {
                "edition": "public-v1",
                "as_of": presentation["as_of"],
                "products": [key for key in presentation["products"] if key in product_history["products"]],
                "series": [
                    {**fields(row, "id title"), "tracks": strings(row["tracks"])}
                    for row in presentation["series"]
                ],
                "stars": {
                    kind: {
                        key: value
                        for key, value in presentation["stars"].get(kind, {}).items()
                        if key in keys and isinstance(value, str)
                    }
                    for kind, keys in active.items()
                },
            },
            "history_preview": {
                "edition": "public-v1",
                "models": model_preview,
                "model_knowledge": scope,
                "organizations": self.organizations(preview["organizations"]),
                "engineering": self.engineering(preview["engineering"]),
                "products": product_preview,
                "supplements": {},
            },
            "product_history": product_history,
            "knowledge": {
                "edition": "public-v1",
                "articles": articles,
                "external": {},
                "diagrams": self.diagrams,
                "paths": [],
                "source_endpoints": [],
                "product_log_notes": {},
                "research": research,
                "technology_groups": {
                    key: [identifier for identifier in strings(group) if identifier in self.article_ids]
                    for key, group in knowledge["technology_groups"].items()
                },
            },
            "activity": self.activity(atlas["activity"]),
            "home_updates": {"items": []},
        }
