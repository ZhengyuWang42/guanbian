"""Bounded HTTPS download with durable per-attempt observations."""

import hashlib
import ipaddress
import socket
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from juya.archive import Archive, locked, read_db
from juya.paths import require_archive
from juya.sources import Target, resolve

MAX_BYTES = 5 * 1024 * 1024
RETRYABLE = {408, 429, 500, 502, 503, 504}


class FetchError(ValueError):
    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def check_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.hostname not in {"daily.juya.uk", "raw.githubusercontent.com", "api.github.com"}
    ):
        raise FetchError("Unregistered HTTPS destination")
    for address in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(address[4][0]).is_global:
            raise FetchError("Non-public source address rejected")


def validate_markdown(body: bytes, target: Target, content_type: str) -> None:
    if not body or len(body) > MAX_BYTES:
        raise FetchError("Empty or oversized response")
    text = body.decode("utf-8-sig")
    if "text/html" in content_type.lower() or text.lstrip().lower().startswith(("<!doctype", "<html")):
        raise FetchError("HTML returned instead of Markdown")
    if target.issue_date not in text[:2000] or "#" not in text[:2000]:
        raise FetchError("Markdown header/date does not match requested issue")


def retry_delay(value: str | None, attempt: int) -> float:
    if value:
        try:
            return max(1.0, float(value))
        except ValueError:
            try:
                return max(1.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
            except (ValueError, TypeError):
                pass
    return float(2 ** (attempt - 1))


def sync(
    root: Path,
    source_id: str,
    issue_date: str,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    url_guard: Callable[[str], None] = check_url,
    target_override: Target | None = None,
    run_id: str | None = None,
    initialize: bool = True,
) -> dict[str, Any]:
    target = target_override or resolve(source_id, issue_date)
    if target.source.id != source_id or target.issue_date != issue_date:
        raise ValueError("Target identity mismatch")
    if not initialize:
        require_archive(root)
    with locked(root, create=initialize):
        if not initialize:
            require_archive(root)
        archive = Archive(root)
        try:
            # All commands serialize through the archive lock. This also prevents
            # separate quick invocations from exceeding one request per second.
            sleep(1.0)
            with httpx.Client(
                transport=transport,
                timeout=httpx.Timeout(30.0),
                follow_redirects=False,
                trust_env=False,
                headers={
                    "User-Agent": "JuyaEvolutionAtlas/0.1 (local research archive)",
                    "Accept": "text/markdown,text/plain;q=0.9",
                    "Accept-Encoding": "identity",
                },
            ) as client:
                first_attempt = 0
                if run_id:
                    with closing(read_db(root)) as c:
                        first_attempt = c.execute(
                            "SELECT coalesce(max(attempt),0) FROM fetches WHERE run_id=?", (run_id,)
                        ).fetchone()[0]
                else:
                    run_id = uuid.uuid4().hex
                for attempt in range(1, 4):
                    observation = archive.start(target, run_id, first_attempt + attempt)
                    status: int | None = None
                    headers: dict[str, str] = {}
                    try:
                        url_guard(target.url)
                        with client.stream("GET", target.url) as response:
                            status = response.status_code
                            headers = dict(response.headers)
                            if status != 200:
                                raise FetchError(f"HTTP {status} for registered source")
                            chunks: list[bytes] = []
                            size = 0
                            for chunk in response.iter_bytes():
                                size += len(chunk)
                                if size > MAX_BYTES:
                                    raise FetchError("Response exceeds 5 MiB limit")
                                chunks.append(chunk)
                            body = b"".join(chunks)
                        validate_markdown(body, target, headers.get("content-type", ""))
                        if target.expected_blob:
                            blob = hashlib.sha1(b"blob " + str(len(body)).encode() + b"\0" + body).hexdigest()
                            if blob != target.expected_blob:
                                raise FetchError("Downloaded bytes do not match pinned Git tree blob")
                        return archive.accept(target, observation, body, headers)
                    except KeyboardInterrupt:
                        archive.failed(observation, "interrupted", "KeyboardInterrupt", status)
                        raise
                    except (httpx.HTTPError, OSError, ValueError) as exc:
                        message = f"{type(exc).__name__}: {exc}"
                        archive.failed(observation, "failed", message, status)
                        transient = isinstance(exc, httpx.TransportError) or status in RETRYABLE
                        delay = retry_delay(headers.get("retry-after"), attempt)
                        if not transient or attempt == 3 or delay > 60:
                            # Long Retry-After is not shortened: stop and let a later
                            # explicit invocation retry after the server's deadline.
                            raise FetchError(
                                message + (f"; retry deferred for at least {delay:g}s" if delay > 60 else ""),
                                retry_after=delay if transient else None,
                            ) from exc
                        sleep(delay)
        finally:
            archive.close()
    raise FetchError("No successful response")
