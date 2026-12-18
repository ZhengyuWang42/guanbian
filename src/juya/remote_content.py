"""Project-authored labels and controlled evidence references for repository assets."""

import hashlib
import sqlite3
from typing import Any
from urllib.parse import urlsplit

_FORK = "/baldman-jyh/juya-ai-daily/"
_REPORT_LABELS = {
    "developer_ecosystem": "开发工具观察",
    "model_releases": "发布与接入线索",
    "products": "产品变化线索",
    "rumors_outlook": "前瞻线索",
}


def legacy_fork_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname in {"raw.githubusercontent.com", "github.com"} and parts.path.lower().startswith(
        _FORK
    )


def archived_label(identifier: str, date: str, subject: str, category: str) -> str:
    category_label = _REPORT_LABELS.get(category, "产品报道线索")
    locator = identifier.rsplit("-", 1)[-1][:12]
    return f"{subject} · {category_label} · {date} · {locator}"


def restore_excerpt(
    db: sqlite3.Connection, record: dict[str, Any], document_id: str, locations: dict[str, tuple[str, str]]
) -> dict[str, Any]:
    """Restore original quote fields in a controlled ledger transaction from verified bytes."""
    if "controlled_excerpt" not in record:
        return record
    reference = record["controlled_excerpt"]
    hashes = reference["sha256"]
    if not hashes or hashes.keys() - locations.keys() or hashes.keys() & record.keys():
        raise ValueError("Invalid controlled excerpt fields")
    document = db.execute("SELECT body,sha256 FROM evidence_documents WHERE id=?", (document_id,)).fetchone()
    if document is None:
        raise ValueError("Controlled evidence requires the original document")
    body, digest = document
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("Controlled evidence document hash mismatch")
    result = {key: value for key, value in record.items() if key != "controlled_excerpt"}
    for field, expected_hash in hashes.items():
        start_key, end_key = locations[field]
        start, end = record[start_key], record[end_key]
        if not 0 <= start < end <= len(body):
            raise ValueError("Invalid controlled excerpt byte range")
        excerpt = body[start:end]
        if hashlib.sha256(excerpt).hexdigest() != expected_hash:
            raise ValueError("Controlled excerpt hash mismatch")
        result[field] = excerpt.decode("utf-8")
    return result
