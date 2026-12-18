"""Prepare, verify and activate a paired atlas and source index in an isolated workspace."""

import re
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock

from juya.archive import locked, now, sha256
from juya.content_update import read_run
from juya.content_workspace import (
    IntegrityFailure,
    check_raw,
    digest_object,
    read_object,
    save_json,
    workspace_for,
)
from juya.curation import COLLECTIONS, build_atlas, texts
from juya.parse_integrity import content_errors
from juya.query import connection, dataset_revision
from juya.source_index import build_index, check_safe, load_atlas
from juya.temporal import cutoff

RELEASE_FORMAT = "juya-content-release-1"
APPROVAL_FORMAT = "juya-content-approval-1"


@dataclass(frozen=True)
class Publication:
    manifest: dict[str, Any]
    atlas: dict[str, Any]
    index: dict[str, Any]

    @property
    def metadata(self) -> dict[str, Any]:
        recipe = self.manifest["intent"]
        return {
            "release_id": self.manifest["id"],
            "mode": recipe["mode"],
            "index_revision": recipe["index_revision"],
            "atlas_editions": recipe["atlas_editions"],
            "dataset_revision": recipe["dataset_revision"],
        }


def release_key(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Expected a release ID with 64 lowercase hex digits")
    return value


def read_release(directory: Path, identifier: str) -> Publication:
    manifest = read_object(directory / "manifest.json")
    recipe, approval = manifest["intent"], manifest["approval"]
    if (
        directory.resolve() != directory
        or manifest.get("format") != RELEASE_FORMAT
        or manifest.get("id") != identifier
        or digest_object({"intent": recipe, "approval": approval}) != identifier
        or set(manifest["files"]) != {"atlas.json", "source-index.json"}
    ):
        raise IntegrityFailure("Release manifest or version identity mismatch")
    approve(recipe, approval)
    values = {}
    for file, digest in manifest["files"].items():
        path = directory / file
        if path.resolve() != path or sha256(path.read_bytes()) != digest:
            raise IntegrityFailure(f"Release file SHA-256 mismatch: {file}")
        values[file] = read_object(path)
        check_safe(values[file])
    atlas, index = values["atlas.json"], values["source-index.json"]
    if (
        digest_object(atlas) != recipe["atlas_sha256"]
        or digest_object(index) != recipe["index_sha256"]
        or index["index_revision"] != recipe["index_revision"]
        or {key: seed["edition"] for key, seed in atlas.items() if key != "history_titles"}
        != recipe["atlas_editions"]
    ):
        raise IntegrityFailure("Atlas and source index do not belong to the same approved release")
    return Publication(manifest, atlas, index)


def history(store: Path) -> list[Path]:
    return sorted((store / "activations").glob("*.json"), reverse=True)


def load_publication(
    root: Path, release: str | None = None, *, optional: bool = False, strict_current: bool = False
) -> Publication | None:
    store = workspace_for(root) / "releases"
    entries = history(store)
    if not entries and optional:
        return None
    if release is not None:
        release_key(release)
    for path in entries:
        try:
            activation = read_object(path)
            identifier = release_key(activation["release_id"])
            if release is not None and identifier != release:
                continue
            if activation["manifest_sha256"] != sha256((store / identifier / "manifest.json").read_bytes()):
                raise IntegrityFailure("Activated manifest checksum mismatch")
            return read_release(store / identifier, identifier)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if strict_current:
                raise IntegrityFailure(
                    "Current release failed verification; diagnose before publishing"
                ) from exc
            # Checked, previously activated versions remain readable after corruption.
            continue
    raise IntegrityFailure("No requested, verified activation could be loaded")


def approval_intent(recipe: dict[str, Any]) -> str:
    return digest_object(recipe)


def approve(recipe: dict[str, Any], approval: dict[str, Any]) -> None:
    if (
        approval.get("format") != APPROVAL_FORMAT
        or approval.get("decision") != "approved"
        or approval.get("action") != recipe["action"]
        or approval.get("mode") != recipe["mode"]
        or approval.get("intent_sha256") != approval_intent(recipe)
        or not texts(approval, ("actor", "reason"))
    ):
        raise ValueError("Explicit approval must bind the exact intent SHA-256, action, scope and operator")
    check_safe(approval)


def check_activated_editions(root: Path, atlas: dict[str, Any], draft: dict[str, Any]) -> None:
    changed = tuple(key for key in COLLECTIONS if key in draft)
    if not changed:
        return
    store = workspace_for(root) / "releases"
    seen: set[str] = set()
    for entry in history(store):
        activation = read_object(entry)
        identifier = release_key(activation["release_id"])
        if identifier in seen:
            continue
        directory = store / identifier
        if activation["manifest_sha256"] != sha256((directory / "manifest.json").read_bytes()):
            raise IntegrityFailure("Activated manifest checksum mismatch")
        editions = read_object(directory / "manifest.json")["intent"]["atlas_editions"]
        matching = [key for key in changed if editions[key] == atlas[key]["edition"]]
        if matching:
            previous = read_release(directory, identifier)
            if any(previous.atlas[key] != atlas[key] for key in matching):
                raise IntegrityFailure("An activated edition has different content; assign a new edition")
        seen.add(identifier)


def prepare(
    root: Path, report: dict[str, Any], draft: dict[str, Any], base: Publication | None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if report["status"] != "completed":
        raise ValueError("A completed source and parsing run is required before release")
    observations = [step["result"] for step in report["steps"].values() if "observation_ids" in step]
    for observation in observations:
        check_raw(root, observation["sha256"])
    with closing(connection(root)) as c:
        if (
            c.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or c.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise IntegrityFailure("Publication database integrity or foreign keys failed")
        for step in report["parsed"]["versions"]:
            stored = c.execute(
                "SELECT result_hash FROM parsed_issues WHERE id=? AND version_id=?",
                (step["id"], step["version_id"]),
            ).fetchone()
            if stored is None or stored[0] != step["result_hash"]:
                raise IntegrityFailure("Publication parse checkpoint no longer matches archived data")
        parse_ids = tuple(row["id"] for row in report["parsed"]["versions"])
        if parse_ids and (errors := content_errors(root, c, parse_ids=parse_ids)):
            raise IntegrityFailure("; ".join(errors))
        stamps = [report["finished_at"]] + [
            c.execute(f"SELECT max(recorded_at) FROM {table}").fetchone()[0]
            for table in ("review_decisions", "source_assessments", "event_revisions")
        ]
        horizon = max((stamp for stamp in stamps if stamp), key=cutoff)
        if cutoff(horizon) > cutoff(now()):
            raise ValueError("Future review or event records cannot qualify for publication")
        atlas, changes = build_atlas(
            root, c, base.atlas if base else load_atlas(), draft, horizon, first=base is None
        )
        check_activated_editions(root, atlas, draft)
        index = build_index(root, c, atlas)
        revision = dataset_revision(c)
    index["view"] = "published_source_index"
    check_safe(atlas)
    check_safe(index)
    recipe = {
        "format": RELEASE_FORMAT,
        "action": "publish",
        "mode": report["mode"],
        "run_id": report["id"],
        "parent_release": base.manifest["id"] if base else None,
        "as_of": horizon,
        "source": report["window"]["source"],
        "source_snapshot_id": report["steps"]["index"]["result"]["snapshot_id"],
        "source_observations": observations,
        "source_policy": report["registry"],
        "source_window": report["window"],
        "parse_results": report["parsed"]["versions"],
        "candidate_rule": report["candidate_result"]["rule"],
        "dataset_revision": revision,
        "atlas_editions": {key: seed["edition"] for key, seed in atlas.items() if key != "history_titles"},
        "atlas_sha256": digest_object(atlas),
        "index_sha256": digest_object(index),
        "index_revision": index["index_revision"],
        "index_rule": index["index_version"],
        "index_items": len(index["items"]),
        "draft_sha256": digest_object(draft),
        "changes": changes,
    }
    check_safe(recipe)
    return recipe, atlas, index


def save_release(
    store: Path,
    recipe: dict[str, Any],
    atlas: dict[str, Any],
    index: dict[str, Any],
    approval: dict[str, Any],
) -> Publication:
    identifier = digest_object({"intent": recipe, "approval": approval})
    destination = store / identifier
    if destination.exists():
        return read_release(destination, identifier)
    pending = store / (".pending-" + uuid.uuid4().hex)
    pending.mkdir()
    outputs = {"atlas.json": atlas, "source-index.json": index}
    hashes = {}
    for name, value in outputs.items():
        save_json(pending / name, value)
        hashes[name] = sha256((pending / name).read_bytes())
    save_json(
        pending / "manifest.json",
        {"format": RELEASE_FORMAT, "id": identifier, "intent": recipe, "approval": approval, "files": hashes},
    )
    read_release(pending, identifier)
    pending.rename(destination)
    return read_release(destination, identifier)


def activate(
    store: Path, publication: Publication, previous: str | None, approval: dict[str, Any]
) -> dict[str, Any]:
    identifier = publication.manifest["id"]
    path = store / "activations"
    path.mkdir(exist_ok=True)
    seq = max((int(p.stem.split("-", 1)[0]) for p in history(store)), default=0) + 1
    result = {
        "release_id": identifier,
        "previous": previous,
        "activated_at": now(),
        "approval": approval,
        "manifest_sha256": sha256((store / identifier / "manifest.json").read_bytes()),
    }
    save_json(path / f"{seq:08d}-{identifier}.json", result)
    return result


def publish(
    root: Path, run_id: str, draft_path: Path, *, approval_path: Path | None = None, execute: bool = False
) -> dict[str, Any]:
    workspace = workspace_for(root)
    draft = read_object(draft_path)
    if not execute:
        recipe, _, _ = prepare(root, read_run(root, run_id), draft, load_publication(root, optional=True))
        return {"ok": True, "execute": False, "intent_sha256": approval_intent(recipe), "intent": recipe}
    with FileLock(str(workspace / ".content.lock"), timeout=30), locked(root):
        report = read_run(root, run_id)
        folder = workspace / "runs" / run_id
        base = load_publication(root, optional=True, strict_current=True)
        try:
            if approval_path is None:
                raise ValueError("Publication requires a separate approval file")
            approval = read_object(approval_path)
            if (
                base
                and base.manifest["approval"] == approval
                and base.manifest["intent"]["run_id"] == run_id
                and base.manifest["intent"]["draft_sha256"] == digest_object(draft)
            ):
                result = {"ok": True, "execute": True, "status": "unchanged", **base.metadata}
            else:
                recipe, atlas, index = prepare(root, report, draft, base)
                approve(recipe, approval)
                store = workspace / "releases"
                release = save_release(store, recipe, atlas, index, approval)
                activation = activate(store, release, recipe["parent_release"], approval)
                result = {
                    "ok": True,
                    "execute": True,
                    "status": "activated",
                    **release.metadata,
                    "activation": activation,
                }
        except (OSError, ValueError, KeyError, TypeError) as exc:
            save_json(
                folder / ("publication-failure-" + uuid.uuid4().hex + ".json"),
                {
                    "status": "failed",
                    "at": now(),
                    "reason": str(exc),
                    "run_id": run_id,
                    "active_release": base.manifest["id"] if base else None,
                },
            )
            raise
        if result["status"] != "unchanged" or report.get("publication") is None:
            report["publication"] = result
            save_json(folder / "report.json", report, replace=True)
        return result


def rollback(
    root: Path, target: str, *, approval_path: Path | None = None, execute: bool = False
) -> dict[str, Any]:
    workspace = workspace_for(root)

    def operation() -> dict[str, Any]:
        store = workspace / "releases"
        effective = load_publication(root)
        chosen = load_publication(root, target)
        assert effective is not None and chosen is not None
        if effective.manifest["intent"]["mode"] != chosen.manifest["intent"]["mode"]:
            raise ValueError("Recovery cannot switch between simulation and live releases")
        head = history(store)[0]
        recipe = {
            "format": RELEASE_FORMAT,
            "action": "rollback",
            "mode": chosen.manifest["intent"]["mode"],
            "from": release_key(head.stem.split("-", 1)[1]),
            "to": chosen.manifest["id"],
            "workspace_id": workspace.name,
        }
        if not execute:
            return {"ok": True, "execute": False, "intent_sha256": approval_intent(recipe), "intent": recipe}
        if approval_path is None:
            raise ValueError("Recovery requires a separate approval file")
        approval = read_object(approval_path)
        if recipe["from"] == recipe["to"]:
            latest = read_object(head)
            if latest.get("approval") == approval and approval.get("action") == "rollback":
                approve({**recipe, "from": latest["previous"]}, approval)
                return {"ok": True, "execute": True, "status": "unchanged", **chosen.metadata}
        approve(recipe, approval)
        if recipe["from"] == recipe["to"]:
            return {"ok": True, "execute": True, "status": "unchanged", **chosen.metadata}
        activation = activate(store, chosen, recipe["from"], approval)
        return {
            "ok": True,
            "execute": True,
            "status": "restored_release",
            **chosen.metadata,
            "activation": activation,
        }

    if not execute:
        return operation()
    with FileLock(str(workspace / ".content.lock"), timeout=30):
        return operation()
