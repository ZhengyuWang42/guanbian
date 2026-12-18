"""Versioned index/policy acquisition sharing M0-A's immutable artifact storage."""

import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.robotparser import RobotFileParser

import httpx

from juya.archive import locked, now, put_raw, raw_path, sha256
from juya.catalog_db import connect
from juya.discovery import INDEX_URLS, POLICY_URLS, RSS_URL, parse_index
from juya.sources import SOURCES
from juya.sync import MAX_BYTES, RETRYABLE, FetchError, check_url, retry_delay

USER_AGENT = "JuyaEvolutionAtlas/0.1 (local research archive)"


def source_cooldown(root: Path, source: str) -> str | None:
    with connect(root) as conn:
        cooldown = conn.execute(
            "SELECT MAX(retry_at) FROM resource_observations WHERE source_id=?",
            (source,),
        ).fetchone()[0]
        batch_cooldown = conn.execute(
            "SELECT MAX(t.retry_at) FROM backfill_items t JOIN backfill_batches b ON t.batch_id=b.id "
            "WHERE b.source_id=?",
            (source,),
        ).fetchone()[0]
    latest = max(cooldown or "", batch_cooldown or "")
    return latest if latest > now() else None


def policy_allows(root: Path, source: str, url: str) -> None:
    """Robots controls official requests; licenses never automatically grant publication."""
    if until := source_cooldown(root, source):
        raise ValueError(f"Source retry deferred until {until}")
    with connect(root) as conn:
        if source != "official":
            license_row = conn.execute(
                "SELECT status,sha256 FROM resource_observations WHERE source_id=? "
                "AND kind='content_license' ORDER BY id DESC LIMIT 1",
                (source,),
            ).fetchone()
            if license_row is None or license_row[0] != "stored":
                raise ValueError("Archive content license before discovery/backfill")
            if sha256(raw_path(root, license_row[1]).read_bytes()) != license_row[1]:
                raise ValueError("Corrupt archived content license")
            return
        row = conn.execute(
            "SELECT * FROM resource_observations WHERE source_id=? "
            "AND kind='robots' ORDER BY id DESC LIMIT 1",
            (source,),
        ).fetchone()
    if row is None or row["status"] != "stored":
        raise ValueError("Fetch official robots policy successfully before discovery/backfill")
    body = raw_path(root, row["sha256"]).read_bytes()
    if sha256(body) != row["sha256"]:
        raise ValueError("Corrupt archived robots policy")
    parser = RobotFileParser()
    parser.parse(body.decode("utf-8-sig").splitlines())
    if not parser.can_fetch(USER_AGENT, url):
        raise ValueError("Official robots policy disallows this URL")
    crawl = parser.crawl_delay(USER_AGENT)
    rate = parser.request_rate(USER_AGENT)
    if (crawl and float(crawl) > 1) or (rate and rate.seconds / rate.requests > 1):
        raise ValueError("Source requests a slower rate than this adapter; execution blocked for review")


def fetch_resource(
    root: Path,
    source: str,
    kind: str,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    url_guard: Callable[[str], None] = check_url,
    on_started: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    if kind == "index":
        url = INDEX_URLS[source]
    elif kind == "rss" and source == "official":
        url = RSS_URL
    else:
        if kind not in POLICY_URLS[source]:
            raise ValueError("Unsupported resource kind for this source")
        url = POLICY_URLS[source][kind]
    with locked(root):
        if until := source_cooldown(root, source):
            raise ValueError(f"Source retry deferred until {until}")
        with connect(root, write=True) as conn:
            info = asdict(SOURCES[source])
            conn.execute(
                "INSERT OR IGNORE INTO sources ("
                + ",".join(info)
                + ") VALUES ("
                + ",".join("?" for _ in info)
                + ")",
                tuple(info.values()),
            )
            conn.execute(
                "UPDATE resource_observations SET status='interrupted',finished_at=?,error='Process ended' "
                "WHERE status='started'",
                (now(),),
            )
        if kind in {"index", "rss"}:
            policy_allows(root, source, url)
        with httpx.Client(
            transport=transport,
            timeout=30,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
        ) as client:
            for attempt in range(1, 4):
                sleep(1.0)
                with connect(root, write=True) as conn:
                    cursor = conn.execute(
                        "INSERT INTO resource_observations(source_id,kind,url,started_at,status) "
                        "VALUES (?,?,?,?,'started')",
                        (source, kind, url, now()),
                    )
                    observation = cursor.lastrowid
                status: int | None = None
                headers: dict[str, str] = {}
                try:
                    if on_started is not None and observation is not None:
                        on_started(observation)
                    url_guard(url)
                    with client.stream("GET", url) as response:
                        status, headers = response.status_code, dict(response.headers)
                        if status != 200:
                            raise FetchError(f"HTTP {status} while fetching {kind}")
                        chunks: list[bytes] = []
                        size = 0
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > MAX_BYTES:
                                raise FetchError("Resource exceeds 5 MiB")
                            chunks.append(chunk)
                        body = b"".join(chunks)
                    # Preserve even malformed 200 responses for audit, not as valid catalog.
                    digest, _ = put_raw(root, body)
                    with connect(root, write=True) as conn:
                        conn.execute(
                            "INSERT OR IGNORE INTO artifacts VALUES (?,?,?)", (digest, len(body), now())
                        )
                        conn.execute(
                            "UPDATE resource_observations SET sha256=? WHERE id=?", (digest, observation)
                        )
                    if not body or b"<html" in body[:200].lower():
                        raise ValueError("Empty or HTML resource")
                    entries = parse_index(source, body, rss=kind == "rss") if kind in {"index", "rss"} else []
                    if kind == "robots" and "user-agent:" not in body.decode("utf-8-sig").lower():
                        raise ValueError("Malformed robots policy")
                    snapshot: int | None = None
                    with connect(root, write=True) as conn:
                        if kind in {"index", "rss"}:
                            conn.execute(
                                "INSERT OR IGNORE INTO catalog_snapshots "
                                "(source_id,kind,sha256,recorded_at,entry_count) VALUES (?,?,?,?,?)",
                                (source, kind, digest, now(), len(entries)),
                            )
                            snapshot = int(
                                conn.execute(
                                    "SELECT id FROM catalog_snapshots "
                                    "WHERE source_id=? AND kind=? AND sha256=?",
                                    (source, kind, digest),
                                ).fetchone()[0]
                            )
                            for item in entries:
                                conn.execute(
                                    "INSERT OR IGNORE INTO catalog_entries "
                                    "(snapshot_id,issue_date,url,upstream_commit,expected_blob) "
                                    "VALUES (?,?,?,?,?)",
                                    (
                                        snapshot,
                                        item["issue_date"],
                                        item["url"],
                                        item["upstream_commit"],
                                        item["expected_blob"],
                                    ),
                                )
                        conn.execute(
                            "UPDATE resource_observations SET status='stored',http_status=200,finished_at=?,"
                            "snapshot_id=?,etag=?,last_modified=? WHERE id=?",
                            (now(), snapshot, headers.get("etag"), headers.get("last-modified"), observation),
                        )
                    return {
                        "ok": True,
                        "source": source,
                        "kind": kind,
                        "url": url,
                        "sha256": digest,
                        "size": len(body),
                        "observation_id": observation,
                        "snapshot_id": snapshot,
                        "entries": len(entries),
                    }
                except BaseException as exc:
                    delay = retry_delay(headers.get("retry-after"), attempt)
                    retry_at = (
                        (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
                        if status in RETRYABLE
                        else None
                    )
                    with connect(root, write=True) as conn:
                        conn.execute(
                            "UPDATE resource_observations SET status=?,finished_at=?,error=?,http_status=?,"
                            "retry_at=? WHERE id=?",
                            (
                                "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                                now(),
                                f"{type(exc).__name__}: {exc}",
                                status,
                                retry_at,
                                observation,
                            ),
                        )
                    if isinstance(exc, KeyboardInterrupt):
                        raise
                    if not isinstance(
                        exc, (ValueError, OSError, httpx.HTTPError, KeyError, TypeError, ET.ParseError)
                    ):
                        raise
                    transient = isinstance(exc, httpx.TransportError) or status in RETRYABLE
                    if not transient or attempt == 3 or delay > 60:
                        raise FetchError(
                            f"{exc}; resource observation {observation}; retry_at={retry_at}"
                        ) from exc
                    sleep(delay)
    raise FetchError("No resource result")


def policy_report(root: Path, source: str) -> dict[str, Any]:
    with connect(root) as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM resource_observations WHERE source_id=? "
                "AND kind NOT IN ('index','rss') ORDER BY id",
                (source,),
            )
        ]
    return {
        "source": asdict(SOURCES[source]),
        "public_fulltext_allowed": False,
        "notice": "Robots is access policy, not a content license; source claims are not verified facts",
        "observations": rows,
    }
