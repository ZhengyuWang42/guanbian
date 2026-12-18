"""Strict parsers for trusted indexes. No news parsing, no URL guessing from third parties."""

import json
import re
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from juya.sources import LEGACY_COMMIT

GIT_BASE = "https://raw.githubusercontent.com/Baldman-JYH/juya-ai-daily/" + LEGACY_COMMIT + "/"
INDEX_URLS = {
    "official": "https://daily.juya.uk/issues.json",
    "legacy-github": "https://api.github.com/repos/Baldman-JYH/juya-ai-daily/git/trees/"
    + LEGACY_COMMIT
    + "?recursive=1",
}
RSS_URL = "https://daily.juya.uk/rss.xml"
POLICY_URLS = {
    "official": {"robots": "https://daily.juya.uk/robots.txt"},
    "legacy-github": {"content_license": GIT_BASE + "LICENSE-CONTENT", "code_license": GIT_BASE + "LICENSE"},
}


def iso_date(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Invalid index date")
    return value


def parse_index(source: str, body: bytes, *, rss: bool = False) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if rss:
        if source != "official" or b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
            raise ValueError("Unsupported RSS or XML entities")
        tree = ET.fromstring(body)
        if tree.tag != "rss" or tree.find("./channel") is None:
            raise ValueError("Malformed RSS channel")
        for item in tree.findall("./channel/item"):
            link = item.findtext("link") or ""
            match = re.fullmatch(r"https://daily\.juya\.uk/issues/(\d{4}-\d{2}-\d{2})/", link)
            if not match:
                raise ValueError("RSS item points outside canonical issue path")
            day = iso_date(match[1])
            entries.append(
                {
                    "issue_date": day,
                    "url": f"https://daily.juya.uk/markdown/{day}.md",
                    "upstream_commit": None,
                    "expected_blob": None,
                }
            )
    elif source == "official":
        payload = json.loads(body)
        for item in payload["issues"]:
            day = iso_date(item["date"])
            if item.get("url") != f"/issues/{day}/":
                raise ValueError("Unexpected official index URL")
            entries.append(
                {
                    "issue_date": day,
                    "url": f"https://daily.juya.uk/markdown/{day}.md",
                    "upstream_commit": None,
                    "expected_blob": None,
                }
            )
    elif source == "legacy-github":
        payload = json.loads(body)
        if payload.get("truncated") is not False or payload.get("sha") != LEGACY_COMMIT:
            raise ValueError("Truncated or wrong-commit Git tree")
        for item in payload["tree"]:
            path = item.get("path", "")
            match = re.fullmatch(r"BACKUP/\d+_(\d{4}-\d{2}-\d{2})\.md", path)
            if not match:
                continue  # .gitkeep and test files are intentionally excluded.
            if item.get("type") != "blob" or item.get("mode") not in {"100644", "100755"}:
                raise ValueError("Git issue is not a regular blob")
            if not re.fullmatch(r"[0-9a-f]{40}", item.get("sha", "")):
                raise ValueError("Invalid Git blob ID")
            entries.append(
                {
                    "issue_date": iso_date(match[1]),
                    "url": GIT_BASE + path,
                    "upstream_commit": LEGACY_COMMIT,
                    "expected_blob": item["sha"],
                }
            )
    else:
        raise ValueError("Unknown source")
    if (not entries and not rss) or len(entries) != len({item["issue_date"] for item in entries}):
        raise ValueError("Empty index or duplicate dates; not publishing a partial snapshot")
    return sorted(entries, key=lambda item: item["issue_date"])
