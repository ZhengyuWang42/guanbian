"""Read-only projections of a single compatible frozen Atlas."""

import json
from collections import defaultdict
from datetime import date
from functools import lru_cache
from gzip import compress
from typing import Any
from urllib.parse import quote, urlencode

from juya.archive import sha256

Entry = dict[str, Any]


def recent_nodes(atlas: Entry, reviewed: Entry | None = None) -> Entry:
    """Project reviewed milestones only. Private evidence and refs stay in the source."""
    source = reviewed if reviewed is not None else atlas
    config = source.get("presentation", {})
    cutoff = config.get("as_of")
    if not cutoff:
        return {}
    preview = atlas.get("history_preview", {})
    tech = preview.get("engineering", {})
    groups = {
        "model": preview.get("models", {}).get("items", []),
        "product": atlas.get("product_history", {}).get("items", []),
        "technology": [
            *atlas.get("engineering", {}).get("observations", []),
            *tech.get("observations", []),
            *tech.get("timeline", []),
        ],
    }
    cards: Entry = {}
    evidence: dict[str, set[str]] = {}
    for domain, rows in groups.items():
        reasons = atlas["presentation"].get("stars", {}).get(domain, {})
        metadata = config.get("milestones", {}).get(domain, {})
        for row in rows:
            key = row["id"]
            meta = metadata.get(key, {})
            time = row.get("time") or {}
            role = time.get("role", "")
            if (
                meta.get("category") not in ("field", "lineage")
                or not reasons.get(key, "").strip()
                or not meta.get("sources")
                or row.get("report_id")
                or row.get("product", {}).get("role") == "observation"
                or any(term in role for term in ("观察", "计划", "仓库创建", "抓取"))
                or time.get("precision") != "day"
                or not time.get("value")
                or time["value"] > cutoff
            ):
                continue
            evidence[key] = set(meta["sources"])
            cards[key] = {
                **row,
                "domain": domain,
                "category": meta["category"],
                "impact": reasons[key],
                "applications": [],
            }
    for item in source.get("product_history", {}).get("items", []):
        key = item["id"]
        if key not in cards:
            continue
        for ref in item.get("product", {}).get("refs", []):
            model = ref.get("id")
            if (
                ref.get("kind") != "model"
                or model not in cards
                or cards[model]["domain"] != "model"
                or cards[model]["time"]["value"] != cards[key]["time"]["value"]
                or not evidence[model].intersection(evidence[key])
            ):
                continue
            app = cards.pop(key)
            cards[model]["applications"].append(app)
            if app["category"] == "field":
                cards[model]["category"] = "field"
            break
    if not cards:
        return {}
    days = {k: date.fromisoformat(v["time"]["value"]).toordinal() for k, v in cards.items()}
    latest = max(days.values())
    recent = [k for k in cards if latest - days[k] < 30]
    recent.sort(key=lambda k: (cards[k]["category"] != "field", -days[k], k))
    return {k: cards[k] for k in recent[:4]}


def encode(item: Any) -> bytes:
    return json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()


def recent_knowledge_updates(atlas: Entry) -> list[Entry]:
    """Resolve reading targets from reviewed chapters and existing daily associations."""
    knowledge = atlas["knowledge"]
    articles = {row["id"]: row for row in knowledge["articles"]}
    targets: dict[str, list[tuple[Entry, Entry, Entry]]] = defaultdict(list)
    preview = atlas["history_preview"]
    products = atlas["product_history"]
    models = {row["id"]: row for row in atlas.get("models", {}).get("items", []) + preview["models"]["items"]}
    updates = {row["id"]: row for row in products["items"]}
    for row in preview.get("daily_associations", []):
        if node := models.get(row["model"]):
            targets[row["report"]].append(
                (
                    {"title": node["title"], "path": "/models?" + urlencode({"node": node["id"]})},
                    {
                        "title": "家族 · " + node.get("model", {}).get("series", node["track"]),
                        "path": "/models?" + urlencode({"family": node["track"], "level": "versions"}),
                    },
                    node,
                )
            )
    for row in products.get("daily_associations", []):
        node = updates.get(row["node"])
        product_id = node.get("product", {}).get("product_id") if node else None
        product = products["products"].get(product_id)
        if (
            node
            and product
            and isinstance(product_id, str)
            and (node.get("time") or {}).get("precision") in {"day", "month", "year"}
            and not node.get("report_id")
        ):
            profile = "/products/" + quote(product_id, safe="")
            update_path = profile + "?" + urlencode({"tab": "updates", "update": node["id"]})
            targets[row["report"]].append(
                (
                    {"title": node["title"], "path": update_path},
                    {"title": product["name"] + " 产品主页", "path": profile},
                    node,
                )
            )

    def chapter_link(article: Entry, chapter: str) -> Entry | None:
        if not any(row.get("id") == chapter for row in article.get("depth", {}).get("chapters", [])):
            return None
        return {
            "title": article["title"],
            "path": "/knowledge/" + quote(article["id"], safe="") + "?" + urlencode({"chapter": chapter}),
        }

    cards = []
    for row in knowledge.get("research", {}).get("impact", []):
        article = articles.get(row.get("article"))
        if row["state"] != "edit" or not article or not row.get("chapter"):
            continue
        reading = chapter_link(article, row["chapter"])
        if reading is None:
            continue
        linked = {entry[0]["path"]: entry for entry in targets[row["report"]]}
        explicit = [
            entry for entry in linked.values() if reading["path"] in entry[2].get("research_links", [])
        ]
        candidates = explicit or list(linked.values())
        primary = candidates[0][0] if len(candidates) == 1 else reading
        related = [{**reading, "title": "知识修订 · " + reading["title"]}]
        for route, parent, node in sorted(linked.values(), key=lambda entry: entry[0]["path"]):
            related.extend((route, parent))
            for path in node.get("research_links", []):
                if path.startswith("/knowledge/") and "?chapter=" in path:
                    identifier, chapter = path.removeprefix("/knowledge/").split("?chapter=", 1)
                    if identifier in articles and (link := chapter_link(articles[identifier], chapter)):
                        related.append(link)
        unique: dict[str, Entry] = {}
        for item in related:
            if item["path"] != primary["path"]:
                unique.setdefault(item["path"], item)
        cards.append(
            {
                **{key: row[key] for key in ("article", "chapter", "report", "issue_date")},
                "title": primary["title"],
                "path": primary["path"],
                "summary": row.get("note", ""),
                "related": list(unique.values()),
            }
        )
    return cards[-4:]


def summary(article: Entry, *, fields: bool = False) -> Entry:
    concise = {
        **article,
        "paragraphs": article["paragraphs"][: 4 if article["kind"] == "history" else 1],
        "sources": article["sources"] if article["kind"] == "history" else [],
    }
    for key in ("features", "experiments", "observations", "model_comparisons"):
        if not (fields and key == "observations"):
            concise.pop(key, None)
    if "depth" in article:
        concise["depth"] = {**article["depth"], "chapters": []}
    return concise


def searchable(article: Entry) -> Entry:
    if "depth" not in article:
        return article
    return {
        **article,
        "depth": {
            **article["depth"],
            "chapters": [
                {
                    **chapter,
                    "citations": [],
                    "blocks": [search_block(block) for block in chapter["blocks"]],
                }
                for chapter in article["depth"]["chapters"]
            ],
        },
    }


def search_block(block: Entry) -> Entry:
    if block["type"] == "figure":
        return block
    if "text" in block:
        text = block["text"]
    elif block["type"] == "list":
        text = " ".join(block["items"])
    elif block["type"] == "table":
        text = " ".join(cell for row in block["rows"] for cell in row)
    else:
        text = " ".join(item["title"] for item in block["items"])
    return {"type": "paragraph", "text": text}


class AtlasDelivery:
    def __init__(self, atlas: Entry):
        self.atlas = atlas
        self.knowledge = atlas["knowledge"]
        self.articles = {row["id"]: row for row in self.knowledge["articles"]}
        self.version = sha256(encode(atlas))
        self.manifest = {
            "version": self.version,
            "editions": {key: data["edition"] for key, data in atlas.items() if "edition" in data},
            "asset_sha256": {key: sha256(encode(data)) for key, data in atlas.items()},
        }
        self.cached = lru_cache(maxsize=48)(self._render)
        self.compressed = lru_cache(maxsize=48)(self._compress)

    def _compress(self, key: str, identifier: str) -> bytes:
        return compress(self.cached(key, identifier), compresslevel=4, mtime=0)

    def branch(self, kind: str) -> Entry:
        atlas = self.atlas
        key = "engineering" if kind == "technology" else kind
        preview = atlas["history_preview"]
        data = {key: atlas[key], "history_preview": {key: preview[key]}}
        if activity := atlas.get("activity"):
            data["activity"] = {
                **activity,
                "tracks": {key: activity["tracks"].get(key, [])},
                "items": [item for item in activity["items"] if item["collection"] == key],
                "historical": [item for item in activity.get("historical", []) if item["collection"] == key],
            }
        if key in ("models", "products"):
            data["history_preview"]["supplements"] = {key: preview.get("supplements", {}).get(key, {})}
        if key == "models":
            data["history_preview"].update(
                model_knowledge=preview["model_knowledge"],
                organizations=preview["organizations"],
                daily_associations=preview.get("daily_associations", []),
            )
        elif key == "products":
            data["product_history"] = atlas["product_history"]
        return data

    def bootstrap(self) -> Entry:
        atlas, knowledge = self.atlas, self.knowledge
        return {
            **{key: atlas[key] for key in ("history", "history_titles", "presentation")},
            "home_nodes": recent_nodes(atlas),
            "knowledge": {
                "edition": knowledge["edition"],
                "external": knowledge["external"],
                "source_endpoints": [],
                "articles": [summary(row) for row in self.articles.values()],
                "diagrams": {},
                "technology_groups": knowledge["technology_groups"],
                "updates": atlas.get("home_updates", {}).get(
                    "items",
                    [
                        {key: row[key] for key in ("article", "chapter", "title", "report", "issue_date")}
                        for row in knowledge["research"]["impact"]
                        if row.get("chapter") and row["state"] == "edit"
                    ][-3:],
                ),
            },
        }

    def article(self, identifier: str) -> Entry:
        article = self.articles.get(identifier)
        if article is None:
            return {"article": None}
        diagrams = self.knowledge["diagrams"]
        used = {
            block["id"]
            for chapter in article.get("depth", {}).get("chapters", [])
            for block in chapter["blocks"]
            if block["type"] == "figure"
        }
        data = {"article": article, "knowledge": {"diagrams": {key: diagrams[key] for key in sorted(used)}}}
        if article.get("family_tracks"):
            data.update(self.family(article))
        if article["kind"] == "product":
            product_history = self.atlas["product_history"]
            data["product_history"] = {**product_history, "items": []}
        return data

    def family(self, article: Entry) -> Entry:
        preview = self.atlas["history_preview"]
        model_scope = preview["model_knowledge"]
        tracks = set(article["family_tracks"])
        generations = {
            key: row
            for key, row in model_scope["generations"].items()
            if row["track"] in tracks and row["organization"] == article["organization"]
        }
        anchors = {row["anchor"] for row in generations.values()}

        def select(collection: Entry) -> Entry:
            return {
                **collection,
                "tracks": [row for row in collection["tracks"] if row["id"] in tracks],
                "items": [row for row in collection["items"] if row["id"] in anchors],
                "relations": [],
            }

        return {
            "models": select(self.atlas["models"]),
            "history_preview": {
                "models": select(preview["models"]),
                "model_knowledge": {
                    "families": {key: row for key, row in model_scope["families"].items() if key in tracks},
                    "generations": generations,
                    "linked_nodes": {
                        key: row for key, row in model_scope["linked_nodes"].items() if key in anchors
                    },
                },
                "supplements": {
                    "models": {
                        key: row
                        for key, row in preview.get("supplements", {}).get("models", {}).items()
                        if key in anchors
                    }
                },
            },
        }

    def product(self, identifier: str) -> Entry:
        history = self.atlas["product_history"]
        product = history["products"].get(identifier)
        if product is None:
            return {"product_history": {**history, "items": [], "products": {}}}
        nodes = [row for row in history["items"] if row["product"]["product_id"] == identifier]
        article = self.articles.get("product-" + product["anchor"])
        preview = self.atlas["history_preview"]
        track = product["track"]
        return {
            "products": {
                **self.atlas["products"],
                "items": [
                    row
                    for row in self.atlas["products"]["items"]
                    if history["linked_nodes"].get(row["id"], {}).get("product_id") == identifier
                ],
            },
            "history_preview": {
                "products": {
                    "tracks": [],
                    "items": [row for row in preview["products"]["items"] if row["track"] == track],
                }
            },
            "product_history": {**history, "items": nodes},
            "article": {**summary(article), "features": article.get("features", [])} if article else None,
            "knowledge": {"product_log_notes": self.knowledge["product_log_notes"]},
        }

    def _render(self, key: str, identifier: str) -> bytes:
        if key == "start":
            data = self.bootstrap()
        elif key == "article":
            data = self.article(identifier)
        elif key == "product":
            data = self.product(identifier)
        elif key == "research":
            data = {"knowledge": {name: self.knowledge[name] for name in ("research", "paths")}}
        elif key == "model-fields":
            data = {
                "knowledge": {
                    "source_endpoints": self.knowledge["source_endpoints"],
                    "articles": [
                        summary(row, fields=True) for row in self.articles.values() if row.get("observations")
                    ],
                }
            }
        elif key == "search":
            data = {
                "search_articles": [searchable(row) for row in self.articles.values()],
                "knowledge": {
                    "source_endpoints": self.knowledge["source_endpoints"],
                    "diagrams": {
                        key: {"title": row["title"], "caption": row["caption"]}
                        for key, row in self.knowledge["diagrams"].items()
                    },
                },
            }
        elif key in ("technology", "models", "products"):
            data = self.branch(key)
            if key == "products":
                data["knowledge"] = {"product_log_notes": self.knowledge["product_log_notes"]}
        else:
            raise LookupError("Unknown Atlas data fragment")
        return encode({"version": self.version, "data": data})
