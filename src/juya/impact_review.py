"""Evidence-linked local review only. Never materialize an atlas or modify a ledger."""

import json
from contextlib import closing
from pathlib import Path
from typing import Any

from juya.archive import sha256
from juya.content_update import read_run
from juya.content_workspace import check_raw, digest_object, read_object, workspace_for
from juya.knowledge_maintenance import checked_report, checked_source
from juya.query import connection
from juya.source_index import check_safe

STATES = {
    "已有覆盖",
    "重复报道",
    "新增候选",
    "建议修订",
    "事实纠错",
    "待补证",
    "冲突",
    "不长期收录",
    "暂不公开",
}


def impacts(
    root: Path, run_id: str, seeds: Path, index: Path, decisions: dict[str, Any] | None
) -> dict[str, Any]:
    workspace_for(root)
    run = read_run(root, run_id)
    if (
        run["mode"] != "online"
        or run["status"] != "completed"
        or digest_object(run["steps"]) != run["steps_sha256"]
    ):
        raise ValueError("Expected completed online batch")
    intent = {k: v for k, v in run["daily"].items() if k not in ("id", "approved")}
    if (
        not intent.get("online")
        or intent["fixture_sha256"] is not None
        or digest_object(intent) != run["daily"]["approved"]
        or digest_object(intent)[:32] != run_id
    ):
        raise ValueError("Unbound capture")
    baseline = intent["knowledge"]
    edition = baseline["edition"]

    def asset(prefix: str) -> dict[str, Any]:
        name = f"{prefix}-{edition}.json"
        b = (seeds / name).read_bytes()
        if sha256(b) != baseline["seeds"][name]:
            raise ValueError("Frozen identity changed")
        return dict(json.loads(b))

    articles = asset("knowledge")["articles"]
    models = asset("history-preview")["models"]["items"]
    products = asset("product-history")["products"]
    identities = {x["id"] for x in articles + models} | {p["anchor"] for p in products.values()}
    data = index.read_bytes()
    links = json.loads(data)
    if (
        links["view"] != "frozen_source_index"
        or links["product_history_edition"] != "product-history-" + edition
        or (decisions is not None and sha256(data) != decisions["index_sha256"])
    ):
        raise ValueError("Wrong source index")
    lookup: dict[str, list[str]] = {}
    for ref in links["items"]:
        lookup.setdefault(ref["url"], []).append(ref["id"])
    rows = {}
    with closing(connection(root)) as c:
        for capture in run["steps"]["archive"]["result"]:
            parse = run["steps"][f"parse/{capture['version_id']}"]["result"]
            row = c.execute(
                """select p.data_json,v.sha256,p.version_id from parsed_issues p
            join versions v on v.id=p.version_id where p.id=?""",
                (parse["id"],),
            ).fetchone()
            if (
                not row
                or row["version_id"] != capture["version_id"]
                or row["sha256"] != capture["sha256"]
                or sha256(row["data_json"].encode()) != parse["result_hash"]
            ):
                raise ValueError("Parse receipt mismatch")
            body = check_raw(root, row["sha256"], capture["size"])
            for item in json.loads(row["data_json"])["items"]:
                span = item["span"]
                if sha256(body[span["start_byte"] : span["end_byte"]]) != span["sha256"]:
                    raise ValueError("Report bytes changed")
                key = digest_object([row["sha256"], span["start_byte"], span["end_byte"]])
                if decisions is None:
                    rows[key] = dict(
                        title=item["title"],
                        issue_date=item["issue_date"],
                        news_id=item["id"],
                        state="待补证",
                        reason="待人工核对",
                        targets=[],
                        source_matches=sorted(
                            {i for link in item["links"] for i in lookup.get(link["url"], [])}
                        ),
                    )
                    continue
                decision = decisions["rows"][key]
                if (
                    decision["state"] not in STATES
                    or not decision["reason"].strip()
                    or not decision["targets"]
                    or set(decision["targets"]) - identities
                    or key in rows
                ):
                    raise ValueError("Invalid decision or unresolved identity")
                rows[key] = dict(
                    decision,
                    title=item["title"],
                    quality=item["quality"],
                    news_id=item["id"],
                    issue_date=item["issue_date"],
                    parse_id=parse["id"],
                    archive_version=row["version_id"],
                    archive_sha256=row["sha256"],
                    fragment_sha256=span["sha256"],
                    byte_span=[span["start_byte"], span["end_byte"]],
                    source_matches=sorted({i for link in item["links"] for i in lookup.get(link["url"], [])}),
                )
    if decisions is not None and set(rows) != set(decisions["rows"]):
        raise ValueError("Decision scope drift")
    return dict(run=run_id, edition=edition, index_sha256=sha256(data), rows=rows)


def preview(
    root: Path, base: Path, report: dict[str, Any], receipts: Path, draft: dict[str, Any], review_hash: str
) -> list[dict[str, Any]]:
    """Bind editor-reviewed text, anchors, stable targets and dates. No automatic semantic verification."""
    workspace_for(root)
    if digest_object(draft) != review_hash or draft["baseline"] != sha256(base.read_bytes()):
        raise ValueError("Reviewed claims or base changed")
    check_safe(draft)
    knowledge = read_object(base)
    ledger = read_object(receipts / "receipts.json")
    chapters = {
        (a["id"], c["id"]): c for a in knowledge["articles"] for c in a.get("depth", {}).get("chapters", [])
    }
    changes = []
    seen = set()
    cache: dict[str, bytes] = {}
    with closing(connection(root)) as db:
        for edit in draft["edits"]:
            pair = edit["article"], edit["chapter"]
            chapter = chapters[pair]
            pos = edit["position"]
            key = digest_object([edit["impact"], *pair, pos])
            if (
                key in seen
                or edit["action"] not in {"替换段落", "段后补充"}
                or digest_object(chapter) != edit["prior"]
                or not edit["text"].strip()
                or not 0 <= pos < len(chapter["blocks"])
                or chapter["blocks"][pos]["type"] != "paragraph"
            ):
                raise ValueError("Duplicate edit or stale paragraph")
            seen.add(key)
            row = report["rows"][edit["impact"]]
            if pair[0] not in row["targets"] or row["state"] not in {"建议修订", "事实纠错"}:
                raise ValueError("Unreviewed target")
            if not edit["sources"]:
                raise ValueError("Missing evidence")
            for i, src in enumerate(edit["sources"]):
                r = ledger[src["key"]]
                if (
                    r.get("http_status") != 200
                    or r.get("sha256") != src["content_sha256"]
                    or r["url"] != src["url"]
                    or r["final_url"] != src["archive_url"]
                    or r["observed_at"] != src["accessed_on"]
                    or not src["anchors"]
                ):
                    raise ValueError("Claim source mismatch")
                checked_source(src, receipts / "official", knowledge["edition"])
                body = (receipts / "official" / (r["sha256"] + ".raw")).read_bytes()
                if len(src["anchors"]) != len(src["offsets"]) or any(
                    not 0 <= start < end <= len(body) or body[start:end] != anchor.encode()
                    for anchor, (start, end) in zip(src["anchors"], src["offsets"], strict=True)
                ):
                    raise ValueError("Evidence offset mismatch")
                if i == 0:
                    checked_report(db, root, dict(row, source=src), cache)
            changes.append(dict(edit, id=key, title=chapter["title"], before=chapter["blocks"][pos]["text"]))
    return changes


def main() -> None:
    """Recompute the impact list and optionally validate a reviewed local draft."""
    import argparse

    from juya.content_workspace import PROJECT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolated", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--review-dir", type=Path, required=True)
    parser.add_argument("--review-hash")
    parser.add_argument(
        "--inventory", action="store_true", help="List keyed rows before editorial assignment"
    )
    args = parser.parse_args()
    folder = args.review_dir
    seeds = PROJECT / "seeds"
    report = impacts(
        args.isolated,
        args.run_id,
        seeds,
        folder / "source-index.json",
        None if args.inventory else read_object(folder / "decisions.json"),
    )
    if args.review_hash:
        report["changes"] = preview(
            args.isolated,
            seeds / ("knowledge-" + report["edition"] + ".json"),
            report,
            folder,
            read_object(folder / "draft.json"),
            args.review_hash,
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))


def paragraph_preview(
    root: Path, base: Path, report: dict[str, Any], receipts: Path, draft: dict[str, Any], review_hash: str
) -> list[dict[str, Any]]:
    """Build touched chapters in memory only, with original positions and citation bindings."""
    from copy import deepcopy

    changes = preview(root, base, report, receipts, draft, review_hash)
    raw = base.read_bytes()
    knowledge = json.loads(raw)
    if sha256(raw) != draft["baseline"]:
        raise ValueError("Baseline changed during review")
    articles = {a["id"]: a for a in knowledge["articles"]}
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    slots: set[tuple[str, str, int]] = set()
    for edit in changes:
        pair = edit["article"], edit["chapter"]
        slot = (*pair, edit["position"])
        if slot in slots:
            raise ValueError("Conflicting edits at one original position")
        slots.add(slot)
        grouped.setdefault(pair, []).append(edit)
    fragments = []
    sources_by_article = {aid: {s["key"]: s for s in articles[aid]["sources"]} for aid, _ in grouped}
    for (aid, cid), edits in grouped.items():
        article = articles[aid]
        chapter = deepcopy(next(c for c in article["depth"]["chapters"] if c["id"] == cid))
        prior = digest_object(chapter)
        sources = sources_by_article[aid]
        bindings: dict[str, Any] = {}
        for edit in sorted(edits, key=lambda e: e["position"], reverse=True):
            pos = edit["position"]
            original = chapter["blocks"][pos]
            if edit["prior"] != prior or original["text"] != edit["before"]:
                raise ValueError("Prior chapter mismatch")
            for src in edit["sources"]:
                key = src["key"]
                existing = sources.get(key)
                if existing and any(existing.get(k) != src[k] for k in ("url", "content_sha256")):
                    raise ValueError("Citation identity conflict")
                sources[key] = src
                if key not in chapter["citations"]:
                    chapter["citations"].append(key)
            bindings[edit["id"]] = edit["sources"]
            paragraphs = edit["text"].split("\n\n")
            if any(not s.strip() for s in paragraphs):
                raise ValueError("Empty editorial paragraph")
            blocks = [{"type": "paragraph", "text": s} for s in paragraphs]
            if edit["action"] == "替换段落":
                if set(original) != {"type", "text"}:
                    raise ValueError("Structured paragraph requires explicit metadata review")
                chapter["blocks"][pos : pos + 1] = blocks
            else:
                chapter["blocks"][pos + 1 : pos + 1] = blocks
        fragments.append(
            dict(article=aid, prior=prior, chapter=chapter, after=digest_object(chapter), bindings=bindings)
        )
    return fragments


if __name__ == "__main__":
    main()
