"""Local follow-up ledger for explicitly designated important candidates."""

import json
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from filelock import FileLock

from juya.content_workspace import PROJECT, digest_object

Entry = dict[str, Any]
LEDGER = PROJECT / "local-reports" / "importance-followup.jsonl"
DECISIONS = PROJECT / "ops" / "importance-decisions.jsonl"


def record_observation(key: str, receipt: Entry) -> None:
    if not key.startswith("important-"):
        return
    item = dict(
        key=key,
        observation=digest_object(receipt),
        url=receipt["url"],
        observed_at=receipt["observed_at"],
        status=receipt.get("http_status"),
        state="evidence_pending" if receipt.get("sha256") else "network_failed",
    )
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(LEDGER) + ".lock", timeout=20):
        if any(row["key"] == key and row["observation"] == item["observation"] for row in rows(LEDGER)):
            return
        with LEDGER.open("a", encoding="utf8") as stream:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")


def rows(path: Path) -> list[Entry]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf8").splitlines() if line.strip()]


def review() -> list[Entry]:
    latest = {}
    for row in rows(LEDGER):
        latest[row["key"]] = row
    decisions = {}
    for row in rows(DECISIONS):
        if not row["reason"].strip() or row["state"] not in {
            "ordinary",
            "included",
            "network_failed",
            "evidence_pending",
        }:
            raise ValueError("Invalid importance decision")
        decisions[row["key"]] = row
    result = []
    for key in sorted(latest.keys() | decisions.keys()):
        event = latest.get(key, {})
        verdict = decisions.get(key, {})
        if event and event["observation"] != verdict.get("observation"):
            verdict = {}
        result.append({**event, **verdict})
    return result


def pending() -> list[Entry]:
    return [row for row in review() if row["state"] in {"network_failed", "evidence_pending"}]


def check_followups(files: dict[str, bytes], manifest: Entry, today: date) -> None:
    """Verify actual public nodes, source backlinks and milestone reasons before approval."""
    for row in review():
        if row["state"] == "ordinary":
            continue
        if row["state"] != "included":
            if (
                row.get("reason")
                and row.get("defer_until")
                and date.fromisoformat(row["defer_until"]) >= today
            ):
                continue
            raise ValueError(f"Important candidate needs review: {row['key']}")

        def shard(name: str) -> Entry:
            data: Entry = json.loads(files[manifest["shards"][name]])["data"]
            return data

        domain = row["domain"]
        if domain == "product":
            nodes = shard("products")["product_history"]["items"]
        elif domain == "model":
            nodes = shard("models")["history_preview"]["models"]["items"]
        elif domain == "technology":
            nodes = shard("technology")["history_preview"]["engineering"]["timeline"]
        else:
            raise ValueError("Unsupported importance domain")
        ids = set(row["nodes"])
        links = set()
        for source in shard("sources")["items"]:
            if source.get("url") != row["url"]:
                continue
            for link in source.get("atlas_links", []):
                parts = urlsplit(link["path"])
                for field, values in parse_qs(parts.query).items():
                    if field in {"node", "observation", "update", "concept"}:
                        links.update(values)
        stars = shard("start")["presentation"]["stars"][domain]
        if (
            not ids
            or not ids <= {n["id"] for n in nodes}
            or not ids <= links
            or row["milestone"] not in ids
            or not stars.get(row["milestone"])
        ):
            raise ValueError(f"Missing public milestone or source: {row['key']}")
