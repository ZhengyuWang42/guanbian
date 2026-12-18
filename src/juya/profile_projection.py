"""Opt-in projection of reviewed profile fields from a paired atlas."""

import hashlib
import json
import re
from typing import Any

Entry = dict[str, Any]


def reviewed_url(policy: Entry, value: Any) -> Any:
    # Only this reviewed announcement has a separately verified clean URL.
    if policy.get("frozen_edition") == "v210-9" and value == (
        "https://ark.volcengine.com/region:cn-beijing/docs/model-release-announcement?cb=20261216"
    ):
        return value.partition("?")[0]
    return value


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def specs(row: Entry, urls: set[str]) -> Entry:
    model = row["model"]
    if row.get("report_id") or row.get("status") == "报道线索" or model["role"] not in {"model", "variant"}:
        return {}
    if not any(
        s.get("access_status") == "accessed"
        and s["url"] in urls
        and re.fullmatch("[a-f0-9]{64}", s.get("content_sha256") or "")
        and s["url"].lower().rstrip("/").endswith("/" + row["title"].lower())
        and s["url"].startswith("https://huggingface.co/")
        for s in row["sources"]
    ):
        return {}
    result: Entry = {}
    if model.get("parameter_basis") == "disclosed" and re.fullmatch(
        r"\d+(?:\.\d+)?[MBT](?: 总／\d+(?:\.\d+)?[MBT] 激活)?", model.get("parameters", "")
    ):
        result.update(parameters=model["parameters"], parameter_basis="disclosed")
    if model.get("architecture") in {
        "Transformer 解码器",
        "Transformer 解码器 · GQA",
        "稀疏 MoE",
        "MoE",
        "自回归 Transformer",
        "Transformer 解码器 · 密集",
        "Transformer",
        "视觉编码器与语言模型",
        "MLA + MoE",
    }:
        result["architecture"] = model["architecture"]
    if model.get("availability") == "发布方模型卡及权重入口":
        result["availability"] = "发布方模型卡及权重入口"
    if re.fullmatch(r"(?:原生 )?[0-9,]+(?:K|k| tokens| 词元)?", model.get("context", "")):
        result["context"] = model["context"]
    return result


def tuples(rows: Any, size: int) -> list[list[str]]:
    if not isinstance(rows, list) or any(
        not isinstance(row, list)
        or len(row) != size
        or any(not isinstance(s, str) or not s.strip() for s in row)
        for row in rows
    ):
        raise ValueError("Invalid editorial profile field")
    return rows


def project_profiles(
    operator: Any, models: list[Entry], history: Entry, articles: list[Entry], scope: Entry
) -> None:
    policy = operator.policy["profile_review"]
    atlas = operator.snapshot["atlas"]
    knowledge = atlas["knowledge"]
    profiles = knowledge.get("profiles", [])
    if not isinstance(policy, dict) or not isinstance(policy.get("fields"), dict):
        raise ValueError("Missing profile field review")
    fields = policy["fields"]
    withheld = policy.get("withhold_product_identity", {})
    if not isinstance(withheld, dict):
        raise ValueError("Invalid identity exclusions")
    if (
        not operator.review
        or not profiles
        or policy
        != {
            "fields": fields,
            **({"withhold_product_identity": withheld} if withheld else {}),
            "edition": knowledge["edition"],
            "profiles_sha256": fingerprint(profiles),
            "rules": "identity-and-card-v2",
            "basis": "editorial-review",
        }
    ):
        raise ValueError("Unbound profile review")
    originals = {i["id"]: i for i in atlas["history_preview"]["models"]["items"]}
    nodes = {i["id"]: i for i in models}
    updates = {i["id"]: i for i in history["items"]}
    products = history["products"]
    # A dated plan may remain in the timeline without asserting a current name or state.
    for key, exclusions in withheld.items():
        product = products[key]
        if not isinstance(exclusions, dict) or set(exclusions) != {"state", "alias"}:
            raise ValueError("Invalid identity exclusions")
        if product.get("state") != exclusions["state"] or exclusions["alias"] not in product["aliases"]:
            raise ValueError("Stale identity exclusions")
        product.pop("state")
        product["aliases"] = [alias for alias in product["aliases"] if alias != exclusions["alias"]]
    chapters = {a["id"]: {c["id"] for c in a.get("depth", {}).get("chapters", [])} for a in articles}
    # Chapter leads may be study prompts. Only reviewed identity fields become summaries.
    # The scope is a closed list of individual field digests, never free-form policy text.
    for path, expected in fields.items():
        domain, key, field = path.split("/")
        if domain == "product" and field in {"summary", "scope"}:
            target_row = products[key]
            raw = atlas["product_history"]["products"][key]
            anchor = updates[target_row["anchor"]]
            if anchor["product"]["product_id"] != key or anchor.get("report_id"):
                raise ValueError("Invalid product identity")
        elif domain == "generation" and field == "summary":
            target_row = scope["generations"][key]
            raw = atlas["history_preview"]["model_knowledge"]["generations"][key]
            anchor = nodes[target_row["anchor"]]
            if anchor["model"]["role"] != "generation" or anchor["model"]["generation"] != key:
                raise ValueError("Invalid generation identity")
        elif domain == "model" and field == "summary":
            target_row = anchor = nodes[key]
            raw = originals[key]
            if anchor["model"]["role"] not in {"model", "variant"} or raw.get("report_id"):
                raise ValueError("Invalid model identity")
        else:
            raise ValueError("Unsupported profile field")
        value = raw[field]
        eligible = {
            s["url"]
            for s in target_row["sources"]
            if operator.by_url[s["url"]][0]["kind"] in {"official", "curated"}
        }
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 160
            or anchor.get("status") == "报道线索"
            or fingerprint([path, value, raw["sources"]]) != expected
            or not any(
                s["url"] in eligible
                and s.get("access_status") == "accessed"
                and re.fullmatch("[a-f0-9]{64}", s.get("content_sha256") or "")
                for s in raw["sources"]
            )
        ):
            raise ValueError("Unverified profile field: " + path)
        target_row[field] = value
        if domain == "generation":
            anchor["summary"] = value
    seen: set[str] = set()
    for p in profiles:
        key = p["id"]
        if key in seen:
            raise ValueError("Duplicate profile")
        seen.add(key)
        is_product = key in products
        obj = products[key] if is_product else nodes[key]
        node = updates[obj["anchor"]] if is_product else obj
        role = "product" if is_product else "model"
        if (
            obj.get("name", obj.get("title")) != p["name"]
            or obj["organization"] != p["org"]
            or obj["time"]["value"] != p["date"]
            or obj["time"]["role"] != p["role"]
            or node.get("report_id")
            or node.get("status") == "报道线索"
            or (is_product and (node["product"]["product_id"] != key or node["product"]["role"] != "product"))
            or (not is_product and node["model"]["role"] not in {"generation", "model", "variant"})
        ):
            raise ValueError("Profile identity mismatch")
        route = "/products/" + key if is_product else "/models?node=" + key
        sources = []
        for title, description, url in tuples(p["refs"], 3):
            url = reviewed_url(operator.policy, url)
            refs = operator.references([{"url": url}], route, p["name"])
            if (
                not refs
                or refs[0]["url"] != url
                or operator.by_url[url][0]["kind"] not in {"official", "curated"}
            ):
                raise ValueError("Missing reviewed profile source: " + url)
            sources.append(dict(refs[0], display_title=title, description=description))
        if not sources or not isinstance(p["lead"], str) or not p["lead"].strip():
            raise ValueError("Empty profile")
        if p.get("format") == "model-introduction":
            if (
                is_product
                or node["model"]["role"] == "generation"
                or not {s["url"] for s in sources} <= {s["url"] for s in node["sources"]}
            ):
                raise ValueError("Introduction requires this model's own public sources")
            node["summary"] = p["lead"]
            continue
        detail: Entry = {
            "facts": tuples(p["facts"], 2),
            "story": tuples(p["story"], 2),
            "reads": tuples(p["reads"], 3),
        }
        if any(chapter not in chapters.get(article, set()) for article, chapter, _ in detail["reads"]):
            raise ValueError("Missing profile reading")
        if role == "model":
            detail["spec"] = tuples(p["spec"], 2)
            if node["model"]["role"] == "generation" and any("参数" in label for label, _ in detail["spec"]):
                raise ValueError("Generation cannot inherit a variant size")
        else:
            detail["productId"] = key
            detail["history"] = tuples(p["history"], 4)
            for date, _, _, event in detail["history"]:
                item = updates[event]
                if (
                    item.get("report_id")
                    or item["time"]["value"] != date
                    or item["product"]["product_id"] != key
                    or not item["sources"]
                ):
                    raise ValueError("Invalid product history")
        obj.update(summary=p["lead"], sources=sources, profile=detail)
        if not is_product and node["model"]["role"] == "generation":
            generation = scope["generations"][node["model"]["generation"]]
            if generation["anchor"] != key:
                raise ValueError("Mismatched generation")
            generation["summary"] = p["lead"]
    for node in models:
        if "profile" not in node:
            node["model"].update(specs(originals[node["id"]], {s["url"] for s in node["sources"]}))
