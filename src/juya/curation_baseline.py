"""Bind maintenance revisions to the adopted delivery, independent of directory names."""

import json
from pathlib import Path
from typing import Any

from juya.archive import sha256
from juya.content_workspace import IntegrityFailure, digest_object

# Production adoption receipt, not a candidate-supplied hash.
ADOPTED = {
    "v210-7": (
        "f98d4e3a3dee079370d2c4a83f3284b5427cb0c1d3fd341b7663974b435ea247",
        "eccb2f549e4290d91370e5987f7eb3c4c87167fbb00e49c49c4f68896b90c57f",
    ),
    "v210-8": (
        "cc9f43786bc2e6e396f5796f495bd042df8ecbe1653b47d0188db24e044ac0eb",
        "3d9aebfdd0598f326e08bb5926a6afe89c5b186318f6f4fd2197cb81ed33200e",
    ),
}


def adopted_baseline(folder: Path, receipts: Path, edition: str) -> dict[str, Any]:
    pair, evidence = ADOPTED[edition]
    names = ["snapshot.json", "source-index.json"]
    names.extend(
        f"{group}-{edition}.json"
        for group in ("atlas-curation", "history-preview", "knowledge", "presentation", "product-history")
    )
    snapshot = (folder / "snapshot.json").read_bytes()
    hashes = {name: sha256((folder / name).read_bytes()) for name in names if name != "snapshot.json"}
    hashes["snapshot.json"] = sha256(snapshot)
    if digest_object(hashes) != pair or sha256(receipts.read_bytes()) != evidence:
        raise IntegrityFailure("Not the adopted baseline")
    atlas = json.loads(snapshot)["atlas"]
    if not isinstance(atlas, dict):
        raise IntegrityFailure("Missing adopted atlas")
    return atlas


def compilation_baseline(pins: dict[str, Any], target: str) -> dict[str, Any]:
    parent = f"v210-{int(target.split('-')[1]) - 1}"
    if parent not in ADOPTED:
        raise IntegrityFailure("Unregistered parent edition")
    folder = Path(pins["baseline_delivery"])
    baseline = adopted_baseline(folder, Path(pins["baseline_receipts"]), parent)
    if pins["snapshot"] != sha256((folder / "snapshot.json").read_bytes()):
        raise IntegrityFailure("Unexpected compilation snapshot")
    return baseline


def check_inheritance(before: dict[str, Any], after: dict[str, Any]) -> None:
    """Allow new identities, never edits to existing records or their order."""

    # A new product may add a complete set of identity records. Existing rows
    # still go through the recursive comparison below, including their order.
    products = after["product_history"]
    prior = before["product_history"]
    added = set(products.get("products", {})) - set(prior.get("products", {}))
    try:
        if added:
            tracks = products["tracks"]
            families = products["families"]
            links = products["official_links"]
            visible = after["presentation"]["products"]
            anchors = set()
            family_ids = set()
            for key in added:
                item = products["products"][key]
                anchor = item["anchor"]
                family = item["family"]
                if (
                    item["id"] != key
                    or item["track"] != anchor
                    or anchor in anchors
                    or any(t["id"] == anchor for t in prior["tracks"])
                    or [t["organization"] for t in tracks if t["id"] == anchor] != [item["organization"]]
                    or families.get(family, {}).get("organization") != item["organization"]
                    or key in prior["official_links"]
                    or not links.get(key)
                    or not links[key].get("homepage")
                    or links[key]["homepage"] not in {source["url"] for source in item["sources"]}
                    or key in before["presentation"]["products"]
                    or not all((key, anchor, family, item["organization"]))
                    or visible.count(key) != 1
                ):
                    raise IntegrityFailure("Incomplete new product identity")
                anchors.add(anchor)
                family_ids.add(family)
            if (
                len(tracks) != len(prior["tracks"]) + len(added)
                or len(visible) != len(before["presentation"]["products"]) + len(added)
                or set(links) - set(prior["official_links"]) != added
                or not (set(families) - set(prior["families"])) <= family_ids
            ):
                raise IntegrityFailure("Unexpected product identity additions")

    except (KeyError, TypeError, AttributeError) as exc:
        raise IntegrityFailure("Malformed product registration") from exc

    # A new reason and its evidence must be registered together for a new identity.
    extensions: set[str] = set()
    for domain in ("model", "product", "technology"):
        old_view, new_view = before["presentation"], after["presentation"]
        reasons = new_view.get("stars", {}).get(domain, {})
        milestones = new_view.get("milestones", {}).get(domain, {})
        extra = reasons.keys() - old_view.get("stars", {}).get(domain, {}).keys()
        if extra != milestones.keys() - old_view.get("milestones", {}).get(domain, {}).keys():
            raise IntegrityFailure("Unpaired milestone and reason")
        if not extra:
            continue

        def identities(view: dict[str, Any], domain: str) -> dict[str, Any]:
            rows = (
                view["product_history"]["items"]
                if domain == "product"
                else view["history_preview"]["models"]["items"]
                if domain == "model"
                else view["history_preview"]["engineering"]["timeline"]
            )
            return {row["id"]: row for row in rows}

        prior_ids, current = identities(before, domain), identities(after, domain)
        for key in extra:
            row = current.get(key, {})
            meta = milestones[key]
            if (
                key in prior_ids
                or not row.get("time")
                or row.get("report_id")
                or not isinstance(reasons[key], str)
                or not reasons[key].strip()
                or meta.get("category") not in ("field", "lineage")
                or not meta.get("sources")
                or meta["sources"] != [ref["url"] for ref in row.get("sources", [])]
            ):
                raise IntegrityFailure("Invalid new milestone")
        extensions.update((f"/stars/{domain}", f"/milestones/{domain}"))

    def compare(old: Any, new: Any, path: str) -> None:
        if type(old) is type(new) and old == new:
            return
        if isinstance(old, dict) and isinstance(new, dict):
            product_extension = (
                added and group == "product_history" and path in {"/products", "/families", "/official_links"}
            )
            if (
                new.keys() - old.keys()
                and not product_extension
                and not (group == "presentation" and path in extensions)
                and path
                not in {
                    "/organizations",
                    "/model_knowledge/families",
                    "/model_knowledge/linked_nodes",
                    "/model_knowledge/generations",
                }
            ):
                raise IntegrityFailure(f"Unexpected inherited field: {path}")
            for key, value in old.items():
                if key not in new:
                    raise IntegrityFailure(f"Missing inherited field: {path}/{key}")
                if not path and key in {"edition", "previous_edition", "as_of", "observed_on"}:
                    continue
                compare(value, new[key], f"{path}/{key}")
            return
        if (
            isinstance(old, list)
            and isinstance(new, list)
            and (
                path
                in {
                    "/engineering/timeline",
                    "/models/items",
                    "/models/tracks",
                    "/items",
                    "/daily_associations",
                    "/profiles",
                    "/series",
                }
                or (
                    added and (group, path) in {("product_history", "/tracks"), ("presentation", "/products")}
                )
            )
        ):
            it = iter(new)
            if all(any(row == candidate for candidate in it) for row in old):
                return
        raise IntegrityFailure(f"Changed inherited record: {path}")

    for group in ("history_preview", "product_history", "knowledge", "presentation"):
        compare(before[group], after[group], "")
