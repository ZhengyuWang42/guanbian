"""Build and verify an independent static release from frozen inputs only."""

import argparse
import hashlib
import html
import json
import re
import stat
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from juya.atlas_delivery import AtlasDelivery, Entry, recent_nodes
from juya.public_projection import ID, Projection, denied_text, ids, inspect_text, inspect_tree

CONTRACT = "juya-public-static-v1"
HEX = re.compile(r"[a-f0-9]{64}\Z")
FRONTEND = re.compile(r"assets/[A-Za-z0-9_-]+\.(?:js|css|woff2?|ttf|svg)\Z")
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}\Z")
POLICY_KEYS = {
    "version",
    "frozen_edition",
    "snapshot_sha256",
    "source_sha256",
    "atlas_version",
    "index_revision",
    "data_revision",
    "crosswalk_sha256",
    "source_hosts",
    "reading_articles",
    "state",
    "generated_at",
}
REVIEW_KEYS = {"readings", "reference_ids", "diagram_ids", "attributions"}
ARTICLE_SOURCE_EXCLUSIONS = "excluded_article_source_keys"


def validate_content_review(review: Any) -> None:
    if not isinstance(review, dict) or set(review) - {ARTICLE_SOURCE_EXCLUSIONS} != REVIEW_KEYS:
        raise ValueError("Invalid detailed public content review scope")
    for name in ("reference_ids", "diagram_ids"):
        keys = review[name]
        if (
            not isinstance(keys, list)
            or any(not isinstance(key, str) or not ID.fullmatch(key) for key in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("Invalid source or diagram review identity")
    readings = review["readings"]
    if not isinstance(readings, dict) or any(
        not ID.fullmatch(identifier)
        or not isinstance(scope, dict)
        or set(scope) != {"paragraphs", "lead", "chapters"}
        or type(scope["lead"]) is not bool
        or not isinstance(scope["chapters"], dict)
        or any(not ID.fullmatch(chapter) for chapter in scope["chapters"])
        for identifier, scope in readings.items()
    ):
        raise ValueError("Invalid detailed reading selections")
    if not isinstance(review["attributions"], list) or not review["attributions"]:
        raise ValueError("Detailed content review requires attribution entries")
    exclusions = review.get(ARTICLE_SOURCE_EXCLUSIONS, {})
    if not isinstance(exclusions, dict) or any(
        not ID.fullmatch(article)
        or not isinstance(keys, list)
        or not keys
        or any(not isinstance(key, str) or not ID.fullmatch(key) for key in keys)
        or len(set(keys)) != len(keys)
        for article, keys in exclusions.items()
    ):
        raise ValueError("Invalid article source exclusion")


def attribution_file(rows: list[Entry], denied: re.Pattern[str], *, reader: bool = False) -> bytes:
    lines = ["观变 · 本地公开候选来源与归因", "著作权与发布审批以具体资产及独立回执为准。"]
    if reader:
        lines = ["观变 · 内容来源与归因", "引用或使用资料时，请查阅各来源的许可条件。"]
    for row in rows:
        if (
            not isinstance(row, dict)
            or set(row) != {"name", "url", "use", "conditions"}
            or any(not isinstance(value, str) or not value.strip() for value in row.values())
        ):
            raise ValueError("Invalid public attribution")
        url = urlsplit(row["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query:
            raise ValueError("Attribution requires a clean public HTTPS URL")
        lines.extend(("", row["name"], row["url"], row["use"], row["conditions"]))
    content = "\n".join(lines) + "\n"
    inspect_text(content, denied)
    return content.encode()


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def json_object(data: bytes) -> Entry:
    def unique(entries: list[tuple[str, Any]]) -> Entry:
        result = dict(entries)
        if len(result) != len(entries):
            raise ValueError("Duplicate JSON key")
        return result

    value = json.loads(data, object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def is_redirect(path: Path) -> bool:
    info = path.lstat()
    return path.is_symlink() or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def frozen_pair(input_dir: Path, policy: Entry) -> tuple[Entry, Entry]:
    if not isinstance(policy.get("reader_mode", False), bool):
        raise ValueError("Invalid public reader mode")
    if "site_version" in policy and (
        not policy.get("reader_mode")
        or not re.fullmatch(r"V[0-9]+[.][0-9]+(?:[.][0-9]+)?", str(policy["site_version"]))
    ):
        raise ValueError("Invalid reader site version")
    if "creator_script_sha256" in policy and (
        not policy.get("reader_mode") or not HEX.fullmatch(str(policy["creator_script_sha256"]))
    ):
        raise ValueError("Invalid creator script identity")
    optional = {"navigation_nodes", "content_review", "reader_mode", "site_version", "creator_script_sha256"}
    optional.add("profile_review")
    if set(policy) - optional != POLICY_KEYS or policy["state"] not in {"review", "simulation"}:
        raise ValueError("Invalid public review policy")
    if "content_review" in policy:
        validate_content_review(policy["content_review"])
        if policy["reading_articles"]:
            raise ValueError("Detailed body scopes require empty legacy article selections")
    if not all(
        HEX.fullmatch(policy[key])
        for key in POLICY_KEYS
        if key.endswith("_sha256") or key in {"atlas_version", "index_revision", "data_revision"}
    ):
        raise ValueError("Invalid private identity in review policy")
    if not ID.fullmatch(policy["version"]) or not re.fullmatch(r"v\d+-\d+", policy["frozen_edition"]):
        raise ValueError("Invalid policy version or frozen edition")
    if datetime.fromisoformat(policy["generated_at"]).utcoffset() is None:
        raise ValueError("Public generation time requires a time zone")
    if not isinstance(policy["source_hosts"], dict) or any(
        not HOST.fullmatch(host) or host.endswith((".local", ".internal")) or not isinstance(label, str)
        for host, label in policy["source_hosts"].items()
    ):
        raise ValueError("Invalid source host scope")
    if not isinstance(policy["reading_articles"], list) or not all(
        isinstance(key, str) and ID.fullmatch(key) for key in policy["reading_articles"]
    ):
        raise ValueError("Invalid body review scope")
    for path in (input_dir, input_dir / "snapshot.json", input_dir / "source-index.json"):
        if is_redirect(path):
            raise ValueError("Frozen inputs must be independent files")
    frozen = (input_dir / "snapshot.json").read_bytes()
    source = (input_dir / "source-index.json").read_bytes()
    if checksum(frozen) != policy["snapshot_sha256"] or checksum(source) != policy["source_sha256"]:
        raise ValueError("Frozen input hash mismatch")
    snapshot, index = json_object(frozen), json_object(source)
    if (
        snapshot["sources"] != index
        or snapshot["dataset_revision"] != policy["data_revision"]
        or index["view"] != "frozen_source_index"
        or index["index_revision"] != policy["index_revision"]
        or snapshot["atlas"]["knowledge"]["edition"] != "knowledge-" + policy["frozen_edition"]
        or AtlasDelivery(snapshot["atlas"]).version != policy["atlas_version"]
    ):
        raise ValueError("Frozen Atlas, data revision and source index are not paired")
    return snapshot, index


def read_crosswalk(path: Path, policy: Entry) -> re.Pattern[str]:
    data = path.read_bytes()
    if checksum(data) != policy["crosswalk_sha256"]:
        raise ValueError("Restricted text registry digest mismatch")
    registry = json_object(data)
    if not registry["quotes"] or not registry["titles"]:
        raise ValueError("Missing Phase 2C restricted text registry")
    return denied_text(registry)


def check_projection(atlas: Entry, source_index: Entry, ledger: Entry) -> None:
    model_groups = [atlas["models"], atlas["history_preview"]["models"]]
    models = set.union(*(ids(group["items"]) for group in model_groups))
    for collection in model_groups:
        if any(row["from"] not in models or row["to"] not in models for row in collection["relations"]):
            raise ValueError("Unresolved public model relationship")
    articles = ids(atlas["knowledge"]["articles"])
    products = set(atlas["product_history"]["products"])
    updates = {row["id"]: row["product"]["product_id"] for row in atlas["product_history"]["items"]}
    report_updates = {row["id"] for row in atlas["product_history"]["items"] if row.get("report_id")}
    if set(updates.values()) - products:
        raise ValueError("Unresolved public product identity")
    source_ids = ids(source_index["items"])
    source_urls = {row["url"] for row in source_index["items"]}
    for row in source_index["items"]:
        for ref in row.get("atlas_links", []):
            route = ref["path"]
            if route.startswith("/knowledge/") and route.removeprefix("/knowledge/") in articles:
                continue
            if route.startswith("/models?node=") and route.removeprefix("/models?node=") in models:
                continue
            if route.startswith("/products?"):
                parameters = parse_qsl(route.removeprefix("/products?"), strict_parsing=True)
                query_values = dict(parameters)
                node = query_values.get("node", "")
                if (
                    len(parameters) == 4
                    and set(query_values) == {"content", "level", "product", "node"}
                    and query_values["content"] == "report"
                    and query_values["level"] == "materials"
                    and node in report_updates
                    and updates.get(node) == query_values["product"]
                ):
                    continue
            if route.startswith("/products/"):
                product, _, query = route.removeprefix("/products/").partition("?")
                if product in products and (
                    not query
                    or query.startswith("tab=updates&update=")
                    and updates.get(query.split("=", 2)[-1]) == product
                ):
                    continue
            raise ValueError("Unresolved public source backlink")
    for context in ledger["contexts"]:
        for row in context["items"]:
            if not row["source_ids"] or set(row["source_ids"]) - source_ids:
                raise ValueError("Unresolved public ledger source")
    if any(
        row["report"] not in source_ids or row["article"] not in articles
        for row in atlas["knowledge"]["research"]["impact"]
    ):
        raise ValueError("Unresolved public knowledge impact")
    if any(
        row.get("report_id") and row["report_id"] not in source_ids
        for row in atlas["activity"]["items"]
        + atlas["activity"]["historical"]
        + atlas["product_history"]["items"]
    ):
        raise ValueError("Unresolved public report source")

    knowledge = atlas["knowledge"]
    for article in knowledge["articles"]:
        keys = {ref["key"] for ref in article["sources"]}
        for chapter in article.get("depth", {}).get("chapters", []):
            if set(chapter["citations"]) - keys or any(
                block["type"] == "figure" and block["id"] not in knowledge["diagrams"]
                for block in chapter["blocks"]
            ):
                raise ValueError("Unresolved public reading citation or illustration")

    def links(value: Any) -> None:
        if isinstance(value, dict):
            if "url" in value and value["url"] not in source_urls:
                raise ValueError("Unreviewed public citation URL")
            for item in value.values():
                links(item)
        elif isinstance(value, list):
            for item in value:
                links(item)

    links(atlas)


def projection(
    snapshot: Entry, index: Entry, policy: Entry, denied: re.Pattern[str]
) -> tuple[dict[str, bytes], Entry, Entry]:
    operator = Projection(snapshot, policy, denied)
    operator.sources(index)
    atlas = operator.atlas()
    source_rows = list(operator.index.values())
    for row in source_rows:
        row["atlas_links"] = list(operator.source_routes.get(row["id"], {}).values())
    source_version = checksum(canonical(source_rows))
    source_index: Entry = {
        "index_version": CONTRACT,
        "index_revision": source_version,
        "view": "published_source_index",
        "items": source_rows,
    }
    ledger = operator.ledger() if not policy.get("reader_mode", False) else {"contexts": []}
    check_projection(atlas, source_index, ledger)
    for value in (atlas, source_index, ledger):
        inspect_tree(value, denied)
    delivery = AtlasDelivery(atlas)
    fragments = {
        key: json_object(delivery.cached(key, ""))["data"]
        for key in ("start", "technology", "models", "products", "research", "model-fields", "search")
    }
    fragments["start"]["home_nodes"] = recent_nodes(atlas, snapshot["atlas"])
    inspect_tree(fragments["start"]["home_nodes"], denied)
    fragments["start"]["activity"] = atlas["activity"]
    fragments["sources"] = source_index
    if not policy.get("reader_mode", False):
        fragments["ledger"] = ledger
    for article in atlas["knowledge"]["articles"]:
        key = article["id"]
        fragments[f"article/{key}"] = delivery.article(key)
    for key in atlas["product_history"]["products"]:
        if not ID.fullmatch(key):
            raise ValueError("Invalid public product fragment identity")
        fragment = delivery.product(key)
        history = fragment["product_history"]
        # Keep sibling metadata available on the page. Other update histories stay in separate shards.
        fragment["product_history"] = {
            **history,
            "products": {
                product: details if product == key else {**details, "sources": []}
                for product, details in history["products"].items()
            },
            "linked_nodes": {
                node: ref for node, ref in history["linked_nodes"].items() if ref["product_id"] == key
            },
        }
        fragments[f"product/{key}"] = fragment
    # Changing the slicing code can change served bytes with the same input Atlas.
    version = checksum(canonical({"fragments": fragments, "contract": CONTRACT, "state": policy["state"]}))
    shards = {name: f"data/{version}/{name}.json" for name in sorted(fragments)}
    files = {}
    for key, path in shards.items():
        value = {"version": version, "source_version": source_version, "key": key, "data": fragments[key]}
        inspect_tree(value, denied)
        files[path] = canonical(value)
    manifest = {
        "contract": CONTRACT,
        "content_version": version,
        "source_index_version": source_version,
        "generated_at": policy["generated_at"],
        "state": policy["state"],
        "shards": shards,
    }
    if "site_version" in policy:
        manifest["site_version"] = policy["site_version"]
        manifest["knowledge_edition"] = policy["frozen_edition"]
    # Private accountability stays outside the served directory.
    original = snapshot["atlas"]
    counts = {
        "knowledge_articles": [len(original["knowledge"]["articles"]), len(atlas["knowledge"]["articles"])],
        "reading_articles_with_text": [
            len(original["knowledge"]["articles"]),
            sum(bool(row["paragraphs"] or row.get("depth")) for row in atlas["knowledge"]["articles"]),
        ],
        "research_paths": [
            len(original["knowledge"]["research"]["paths"]),
            len(atlas["knowledge"]["research"]["paths"]),
        ],
        "model_nodes": [
            len(original["history_preview"]["models"]["items"]),
            len(atlas["history_preview"]["models"]["items"]),
        ],
        "model_relations": [
            len(original["history_preview"]["models"]["relations"]),
            len(atlas["history_preview"]["models"]["relations"]),
        ],
        "product_identities": [
            len(original["product_history"]["products"]),
            len(atlas["product_history"]["products"]),
        ],
        "product_history": [
            len(original["product_history"]["items"]),
            len(atlas["product_history"]["items"]),
        ],
        "sources_link_only": [len(index["items"]), len(source_rows)],
        "activity": [len(original["activity"]["items"]), len(atlas["activity"]["items"])],
        "historical_activity": [
            len(original["activity"]["historical"]),
            len(atlas["activity"]["historical"]),
        ],
        "knowledge_impact": [
            len(original["knowledge"]["research"]["impact"]),
            len(atlas["knowledge"]["research"]["impact"]),
        ],
        "ledger_contexts": [len(snapshot["contexts"]), len(ledger["contexts"])],
    }
    receipt = {
        "policy": policy,
        "counts_internal_projected": counts,
        "excluded_records": dict(operator.excluded),
        "ledger_entries": [
            {"valid_at": row["valid_at"], "knowledge_mode": row["knowledge_mode"], "count": len(row["items"])}
            for row in ledger["contexts"]
        ],
        "shards": len(shards),
    }
    return files, manifest, receipt


def inventory(root: Path) -> dict[str, bytes]:
    result = {}
    if is_redirect(root) or not root.is_dir():
        raise ValueError("Bundle directory must be independent")
    for path in root.rglob("*"):
        if is_redirect(path):
            raise ValueError("Redirected path inside public assets")
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise ValueError("Hard-linked path inside public assets")
            result[path.relative_to(root).as_posix()] = path.read_bytes()
        elif not path.is_dir():
            raise ValueError("Nonregular path inside public assets")
    return result


def inspect_creator_script(text: str, denied: re.Pattern[str]) -> None:
    # Only the approved mailto anchor in a digest-pinned reader build is public.
    email = "ahwangzhengyu1997@163.com"
    anchor = f'"a",{{href:"mailto:{email}",children:"{email}"}}'
    if text.count(anchor) != 1:
        raise ValueError("Expected one exact public contact link")
    # Keep the full restricted registry check, including the original contact text.
    if denied.search(text) or denied.search(html.unescape(unquote(text))):
        raise ValueError("Restricted text in public asset")
    inspect_text(text.replace(anchor, '"a",{}'), denied)


def frontend_files(
    root: Path, denied: re.Pattern[str], *, creator_script_sha256: str | None = None
) -> dict[str, bytes]:
    built = inventory(root)
    entry_files = {"index.html", "LICENSES.txt", "NOTICE-ECHARTS.txt"}
    if not entry_files <= built.keys() or not any(name.endswith(".js") for name in built):
        raise ValueError("Expected a public-static frontend build with license notices")
    creator_found = False
    for key, data in built.items():
        if key not in entry_files and not FRONTEND.fullmatch(key):
            raise ValueError("Unexpected file type or path in public build")
        if not key.endswith((".woff", ".woff2", ".ttf")):
            text = data.decode("utf-8")
            if key.endswith(".js"):
                # React creates an inert script node with this exact, empty string.
                text = text.replace(r"<script><\/script>", "")
            if key.endswith(".js") and creator_script_sha256 == checksum(data):
                if creator_found:
                    raise ValueError("Duplicate creator script")
                inspect_creator_script(text, denied)
                creator_found = True
            else:
                inspect_text(text, denied, markup=key == "index.html")
        if key.endswith(".js"):
            raw = data.decode("utf-8")
            if any(
                token in raw
                for token in ("juya-review-data", "juya-atlas-reference", "候选队列", "完整修订审计")
            ):
                raise ValueError("Private entry point in public JavaScript")
    if creator_script_sha256 is not None and not creator_found:
        raise ValueError("Missing pinned creator script")
    entry = built["index.html"].decode()
    scripts = re.findall(r"<script\b[^>]*>[\s\S]*?</script>", entry, re.IGNORECASE)
    if not scripts or any(
        not re.fullmatch(
            r'<script type="module" crossorigin src="\./assets/[A-Za-z0-9_-]+\.js"></script>', script
        )
        for script in scripts
    ):
        raise ValueError("Unexpected script markup in public HTML")
    if (
        "Content-Security-Policy" not in entry
        or "connect-src &#39;self&#39;" not in entry
        and "connect-src 'self'" not in entry
        or re.search(r"""(?:src|href)=["'](?:/|https?:)""", entry)
    ):
        raise ValueError("Public HTML requires relative assets and same-origin connection policy")
    return built


def prepare(
    input_dir: Path, policy_path: Path, crosswalk: Path, build: Path
) -> tuple[dict[str, bytes], Entry, Entry]:
    policy = json_object(policy_path.read_bytes())
    snapshot, index = frozen_pair(input_dir, policy)
    denied = read_crosswalk(crosswalk, policy)
    data, manifest, receipt = projection(snapshot, index, policy, denied)
    files = frontend_files(build, denied, creator_script_sha256=policy.get("creator_script_sha256")) | data
    if "content_review" in policy:
        files["CONTENT-ATTRIBUTIONS.txt"] = attribution_file(
            policy["content_review"]["attributions"], denied, reader=policy.get("reader_mode", False)
        )
    manifest["files"] = {
        key: {"sha256": checksum(value), "bytes": len(value)} for key, value in sorted(files.items())
    }
    manifest["release_id"] = checksum(canonical(manifest))
    files["manifest.json"] = canonical(manifest)
    receipt.update(
        release_id=manifest["release_id"],
        manifest_sha256=checksum(files["manifest.json"]),
        state=manifest["state"],
        artifact_bytes=sum(map(len, files.values())),
        artifact_files=len(files),
    )
    return files, manifest, receipt


def verify_bundle(bundle: Path, expected: dict[str, bytes]) -> None:
    actual = inventory(bundle)
    if set(actual) != set(expected):
        raise ValueError("Public bundle file inventory mismatch")
    if actual["manifest.json"] != expected["manifest.json"]:
        raise ValueError("Public manifest identity, version or file digest mismatch")
    for path, data in sorted(actual.items()):
        if data != expected[path]:
            raise ValueError(f"Unexpected public bytes: {path}")


def publication_approval(receipt: Entry, approval: Path | None) -> None:
    if receipt["state"] != "review" or approval is None:
        raise ValueError("Public content and dependency rights approval is required")
    record = json_object(approval.read_bytes())
    if set(record) != {"decision", "release_id", "manifest_sha256", "policy_version", "rights_evidence"}:
        raise ValueError("Public approval record has unsupported fields")
    if (
        record["decision"] != "approve_all_bundle_bytes"
        or record["release_id"] != receipt["release_id"]
        or record["manifest_sha256"] != receipt["manifest_sha256"]
        or record["policy_version"] != receipt["policy"]["version"]
        or not isinstance(record["rights_evidence"], str)
        or not record["rights_evidence"].strip()
    ):
        raise ValueError("Public approval does not cover this exact bundle and review policy")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("project", "verify"))
    for option in ("input", "policy", "crosswalk", "build", "bundle"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--for-publication", action="store_true")
    parser.add_argument("--approval", type=Path)
    args = parser.parse_args()
    try:
        files, manifest, receipt = prepare(args.input, args.policy, args.crosswalk, args.build)
        if args.for_publication:
            if args.action != "verify":
                raise ValueError("Public approval applies to a completed, exact bundle")
            from datetime import datetime

            from juya.importance_queue import check_followups
            from juya.temporal import SHANGHAI

            check_followups(files, manifest, datetime.now(SHANGHAI).date())
            publication_approval(receipt, args.approval)
        if args.action == "project":
            target = args.bundle.resolve()
            if any(target.is_relative_to(parent.resolve()) for parent in (args.input, args.build)):
                raise ValueError("Bundle must be outside the frozen input and build directories")
            if args.receipt and (args.receipt.resolve().is_relative_to(target) or args.receipt.exists()):
                raise ValueError("Review receipt requires a new path outside the bundle")
            args.bundle.mkdir(parents=True, exist_ok=False)
            for path, content in files.items():
                output = args.bundle / path
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open("xb") as stream:
                    stream.write(content)
        verify_bundle(args.bundle, files)
        if args.receipt:
            if args.receipt.resolve().is_relative_to(args.bundle.resolve()):
                raise ValueError("Review receipt belongs outside the public bundle")
            with args.receipt.open("xb") as stream:
                stream.write(canonical(receipt))
        print(
            json.dumps(
                {
                    "release_id": manifest["release_id"],
                    "state": manifest["state"],
                    "verified": True,
                    "approved_for_publication": args.for_publication,
                    "files": len(files),
                },
                ensure_ascii=False,
            )
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Public release rejected: {exc}\n")


if __name__ == "__main__":
    main()
