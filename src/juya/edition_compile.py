"""Compile bounded, reviewed changes through the established v210 atlas compiler."""

import json
import re
import tempfile
from contextlib import closing
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from juya.archive import sha256
from juya.content_workspace import PROJECT, TEST_ROOT, digest_object, read_object, save_json
from juya.impact_review import paragraph_preview
from juya.knowledge_maintenance import checked_report, checked_source
from juya.milestone_maintenance import FIELDS, curate, reviewed_importance
from juya.query import connection
from juya.source_index import build_index, report_id

Entry = dict[str, Any]


def apply_fragments(
    knowledge: Entry, draft: Entry, fragments: list[Entry], rows: Entry, labels: Entry, edition: str, day: str
) -> None:
    articles = {a["id"]: a for a in knowledge["articles"]}
    load_chapters = {a["id"]: list(a.get("depth", {}).get("chapters", [])) for a in articles.values()}
    research = knowledge["research"]
    previous = {r["report"] for r in research["impact"]}
    groups: Entry = {}
    seen = set()
    for frag in fragments:
        article = articles[frag["article"]]
        chapters = article["depth"]["chapters"]
        new = frag["chapter"]
        index = next(i for i, x in enumerate(chapters) if x["id"] == new["id"])
        if digest_object(chapters[index]) != frag["prior"] or digest_object(new) != frag["after"]:
            raise ValueError("Stale fragment")
        chapters[index] = new
    for edit in sorted(draft["edits"], key=lambda e: (e["article"], e["chapter"], e["position"])):
        row = rows[edit["impact"]]
        report = report_id(row["parse_id"], row["news_id"])
        aid = edit["article"]
        article = articles[aid]
        slot = [aid, edit["chapter"], edit["position"]]
        if report in previous or tuple(slot) in seen or aid not in row["targets"]:
            raise ValueError("Duplicate report or target")
        seen.add(tuple(slot))
        key = digest_object([report, *slot, edit["action"]])
        refs = []
        for ref in edit["sources"]:
            label = labels[ref["key"]]
            if (label["content_sha256"], label["url"]) != (ref["content_sha256"], ref["url"]):
                raise ValueError("Source label mismatch")
            existing = next((s for s in article["sources"] if s["key"] == ref["key"]), None)
            if existing and existing != label:
                raise ValueError("Source key collision")
            if not existing:
                article["sources"].append(label)
            refs.append(label)
        target = dict(
            article=aid,
            chapter=edit["chapter"],
            position=edit["position"],
            action=edit["action"],
            edit_id=key,
            official=refs[0],
            related_sources=refs[1:],
        )
        primary = groups.setdefault(
            report,
            dict(
                report=report,
                state="edit",
                title=row["title"],
                issue_date=row["issue_date"],
                note=edit["reason"],
                **target,
                targets=[],
            ),
        )
        primary["targets"].append(target)
        orig = next(c for c in load_chapters[aid] if c["id"] == edit["chapter"])
        research["revisions"].append(
            dict(
                article=aid,
                chapter=edit["chapter"],
                title=orig["title"],
                before=orig["blocks"][edit["position"]]["text"] if edit["action"] == "替换段落" else None,
                after=edit["text"],
                previous_edition=knowledge["edition"],
                edition=edition,
                reason=edit["reason"],
                source=refs[0]["url"],
                related_sources=[s["url"] for s in refs[1:]],
                source_observed_at=max(s["accessed_on"] for s in refs),
                recorded_at=day,
                state="本地策展修订",
                timeline=False,
                edit_id=key,
            )
        )
    research["impact"].extend(groups.values())


def check_nodes(atlas: Entry, nodes: list[Entry]) -> None:
    preview = atlas["history_preview"]
    products = atlas["product_history"]
    existing = {
        x["id"] for section in [atlas["models"], preview["models"], products] for x in section["items"]
    }
    models = {x["node"]["id"] for x in nodes if x["domain"] == "model"}
    for change in nodes:
        node = change["node"]
        if node["id"] in existing or not change["observations"]:
            raise ValueError("Duplicate or unsubstantiated node")
        existing.add(node["id"])
        if change["domain"] == "model":
            model = node["model"]
            if (
                model["generation"] in preview["model_knowledge"]["generations"]
                or model.get("parent_id")
                or model["date_basis"] != "release"
            ):
                raise ValueError("Unreviewed model identity or date")
        elif change["domain"] == "product":
            product = node["product"]
            identity = products["products"][product["product_id"]]
            if (
                digest_object(identity) != change["identity_prior"]
                or node["track"] != identity["anchor"]
                or product["role"] not in products["roles"]
                or any(r["id"] not in models for r in product["refs"])
            ):
                raise ValueError("Unresolved product or model link")
        else:
            raise ValueError("Unsupported domain")


def candidate_paths(root: Path, output: Path) -> None:
    work = root.resolve()
    parent = output.resolve().parent
    allowed = (PROJECT / "local-reports", TEST_ROOT)
    if (
        not any(work.is_relative_to(path) and parent.is_relative_to(path) for path in allowed)
        or parent.is_relative_to(work)
        or work.is_relative_to(output.resolve())
        or output.is_symlink()
        or output.is_junction()
    ):
        raise ValueError("Expected separate isolated data and candidate paths")


def compile_pair(
    snapshot: Path,
    root: Path,
    isolated: Path,
    review: Path,
    evidence: Path,
    output: Path,
    edition: str,
    day: str,
    pins: Entry,
    labels: Entry,
) -> Entry:
    """A candidate is visible only after every member and the index have been verified."""
    candidate_paths(root, output)
    stamp = datetime.fromisoformat(pins["exported_at"])
    if stamp.utcoffset() is None or stamp.date().isoformat() != day:
        raise ValueError("Unbound edition date")
    if digest_object(labels) != pins["labels"] or sha256(snapshot.read_bytes()) != pins["snapshot"]:
        raise ValueError("Changed source registry or snapshot")
    if not re.fullmatch(r"v210-[1-9]\d*", edition):
        raise ValueError("Expected v210-N")
    if int(edition.split("-")[1]) >= 8:
        from juya.curation_baseline import compilation_baseline

        if read_object(snapshot)["atlas"] != compilation_baseline(pins, edition):
            raise ValueError("Not the adopted snapshot")
    for key in ("draft", "production-links", "cross-domain", "fragments", "isolated-links"):
        if sha256((review / (key + ".json")).read_bytes()) != pins[key]:
            raise ValueError("Review file changed")
    base = read_object(snapshot)
    atlas = base["atlas"]
    knowledge = atlas["knowledge"]
    draft = read_object(review / "draft.json")
    links = read_object(review / "production-links.json")
    cross = read_object(review / "cross-domain.json")
    if digest_object(draft) != pins["canonical_draft"] or digest_object(atlas) != pins["atlas"]:
        raise ValueError("Unreviewed input")
    nodes = deepcopy(cross["nodes"])
    if not nodes and not draft["edits"]:
        return {"status": "no_changes"}
    if knowledge["edition"] != "knowledge-" + cross["basis"] or edition == cross["basis"]:
        raise ValueError("Edition mismatch")
    check_nodes(atlas, nodes)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        dest = work / "pair"
        dest.mkdir()
        before = work / "base.json"
        before.write_bytes((review / "base.json").read_bytes())
        if read_object(before) != knowledge or sha256(before.read_bytes()) != draft["baseline"]:
            raise ValueError("Wrong knowledge base")
        fragments = paragraph_preview(
            isolated,
            before,
            {"rows": read_object(review / "isolated-links.json")},
            evidence,
            draft,
            pins["canonical_draft"],
        )
        expected = json.loads((review / "fragments.json").read_bytes())
        if [
            {k: x[k] for k in ("article", "prior", "chapter", "after", "bindings")} for x in expected
        ] != fragments:
            raise ValueError("Compiled chapter drift")
        with closing(connection(root)) as db:
            for edit in draft["edits"]:
                checked_report(
                    db, root, dict(links["editorial"][edit["impact"]], source=edit["sources"][0]), {}
                )
        name = "knowledge-" + edition
        apply_fragments(knowledge, draft, fragments, links["editorial"], labels, name, day)
        knowledge.update(previous_edition=knowledge["edition"], edition=name)
        chapter = work / (name + ".json")
        save_json(chapter, knowledge)
        for change in nodes:
            node = change["node"]
            for ref in node["sources"]:
                label = labels[ref["key"]]
                if any(ref[k] != label[k] for k in ("url", "content_sha256", "accessed_on")):
                    raise ValueError("Node source mismatch")
                ref.update(label)
            for ref in change["observations"]:
                checked_source(ref, evidence / "official", edition)
            if draft["edits"]:
                row = links["editorial"][cross["impact"]]
                change["report"] = report_id(row["parse_id"], row["news_id"])
        plan = dict(
            format="juya-atlas-milestones-1",
            edition=edition,
            as_of=day,
            nodes=nodes,
            base_sha256={k: digest_object(atlas[k]) for k in FIELDS},
            importance=reviewed_importance(nodes, edition),
            retained_categories={
                k: {i: v["category"] for i, v in items.items()}
                for k, items in atlas["presentation"]["milestones"].items()
            },
        )
        save_json(work / "plan.json", plan)
        return _freeze_pair(
            snapshot,
            root,
            evidence,
            output,
            pins,
            base,
            work,
            chapter,
            before,
            preserve_body=not draft["edits"],
        )


def compile_profile_pair(
    snapshot: Path, root: Path, evidence: Path, reviewed: Path, output: Path, pins: Entry
) -> Entry:
    """Compile a profile-only revision without changing articles, events or prior observations."""
    candidate_paths(root, output)
    stamp = datetime.fromisoformat(pins["exported_at"])
    if stamp.utcoffset() is None:
        raise ValueError("Unbound profile date")
    for key, path in (
        ("snapshot", snapshot),
        ("reviewed", reviewed),
        ("receipts", evidence / "receipts.json"),
    ):
        if sha256(path.read_bytes()) != pins[key]:
            raise ValueError("Profile input changed")
    base = read_object(snapshot)
    atlas = base["atlas"]
    old = atlas["knowledge"]
    knowledge = read_object(reviewed)
    if old["edition"] != "knowledge-v210-5" or not knowledge.get("profiles"):
        raise ValueError("Wrong profile base")
    receipts = read_object(evidence / "receipts.json")
    if set(receipts) != {"card", "metadata"}:
        raise ValueError("Missing profile observations")
    edition = "v210-6"
    name = "knowledge-" + edition
    observations = [checked_source(receipts[k], evidence / "official", name) for k in sorted(receipts)]
    expected = dict(
        old,
        edition=name,
        previous_edition=old["edition"],
        profiles=knowledge["profiles"],
        profile_observations=observations,
    )
    if expected != knowledge:
        raise ValueError("Changes outside profile scope")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        before = work / "base.json"
        save_json(before, old)
        chapter = work / (name + ".json")
        save_json(chapter, knowledge)
        save_json(
            work / "plan.json",
            dict(
                format="juya-atlas-milestones-1",
                edition=edition,
                as_of=stamp.date().isoformat(),
                nodes=[],
                base_sha256={k: digest_object(atlas[k]) for k in FIELDS},
                importance={},
                retained_categories={
                    k: {i: v["category"] for i, v in items.items()}
                    for k, items in atlas["presentation"]["milestones"].items()
                },
            ),
        )
        (work / "pair").mkdir()
        return _freeze_pair(
            snapshot, root, evidence, output, pins, base, work, chapter, before, preserve_body=True
        )


def _freeze_pair(
    snapshot: Path,
    root: Path,
    evidence: Path,
    output: Path,
    pins: Entry,
    base: Entry,
    work: Path,
    chapter: Path,
    before: Path,
    *,
    preserve_body: bool,
) -> Entry:
    atlas = base["atlas"]
    baseline = None
    target = read_object(work / "plan.json")["edition"]
    if read_object(chapter)["edition"] != "knowledge-" + target:
        raise ValueError("Mismatched edition targets")
    if re.fullmatch(r"v210-[1-9]\d*", target) and int(target.split("-")[1]) >= 8:
        from juya.curation_baseline import check_inheritance, compilation_baseline

        baseline = compilation_baseline(pins, target)
        if read_object(chapter)["previous_edition"] != baseline["knowledge"]["edition"]:
            raise ValueError("Unexpected parent edition")
        staged = read_object(snapshot)["atlas"]
        if staged != atlas and staged != baseline:
            raise ValueError("Staged snapshot differs from compilation inputs")
        check_inheritance(baseline, atlas)
    dest = work / "pair"
    result = curate(snapshot, work / "plan.json", chapter, dest, receipts=evidence / "official", execute=True)
    for key, ref in result["manifest"]["assets"].items():
        part = read_object(dest / (ref["edition"] + ".json"))
        if digest_object(part) != ref["sha256"]:
            raise ValueError("Pair checksum mismatch")
        atlas[key] = part
    if baseline is not None:
        from juya.daily import _check_daily_nodes

        check_inheritance(baseline, atlas)
        _check_daily_nodes(dest, read_object(evidence / "receipts.json"), evidence / "official", target)
    with closing(connection(root)) as db:
        index = build_index(root, db, atlas, frozen=True)
    base["sources"] = index
    base["exported_at"] = pins["exported_at"]
    save_json(dest / "snapshot.json", base)
    save_json(dest / "source-index.json", index)
    if preserve_body and digest_object(atlas["knowledge"]["articles"]) != digest_object(
        read_object(before)["articles"]
    ):
        raise ValueError("Unexpected body change in structural edition")
    hashes = {p.name: sha256(p.read_bytes()) for p in dest.iterdir()}
    if output.exists():
        if hashes != {p.name: sha256(p.read_bytes()) for p in output.iterdir()}:
            raise ValueError("Existing pair differs")
        return dict(status="reused", files=hashes)
    dest.rename(output)
    return dict(status="created", files=hashes)
