"""Bounded official document acquisition with immutable research receipts."""

import gzip
import io
import ipaddress
import socket
import ssl
from datetime import datetime
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from filelock import FileLock

from juya.archive import sha256
from juya.content_workspace import IntegrityFailure, read_object, save_json
from juya.importance_queue import record_observation
from juya.source_index import source_url
from juya.temporal import SHANGHAI

LIMIT = 6_000_000


AGENT = "JuyaAtlas"


def public_address(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    host = parts.hostname
    if not host or parts.scheme != "https" or parts.netloc != host or parts.fragment or "\\" in url:
        raise ValueError("Only direct HTTPS without credentials or explicit ports")
    ips = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not ips or any(not a.is_global or a.is_multicast for a in ips):
        raise ValueError("Non-public official host")
    return host, str(ips[0])


def direct(url: str) -> tuple[int, dict[str, str], bytes]:
    host, ip = public_address(url)
    parts = urlsplit(url)
    context = ssl.create_default_context()
    conn = HTTPSConnection(host, timeout=16, context=context)
    try:
        # Pin the checked address, retaining TLS hostname verification and SNI.
        conn.sock = context.wrap_socket(socket.create_connection((ip, 443), timeout=16), server_hostname=host)
        conn.request(
            "GET",
            (parts.path or "/") + ("?" + parts.query if parts.query else ""),
            headers={"User-Agent": AGENT + " research archive"},
        )
        response = conn.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read(LIMIT + 1)
    finally:
        conn.close()


def capture(key: str, url: str, archive: Path, *, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    receipt: dict[str, Any] = {"key": key, "url": url, "observed_at": datetime.now(SHANGHAI).isoformat()}
    if policy is None:
        policy = {}
    host = urlsplit(url).netloc
    try:
        if host not in policy:
            policy[host] = None
            robots = "https://" + host + "/robots.txt"
            status, headers, rules = direct(robots)
            receipt.update(robots_status=status, robots_sha256=sha256(rules))
            if rules.startswith(b"\x1f\x8b"):
                with gzip.GzipFile(fileobj=io.BytesIO(rules)) as stream:
                    rules = stream.read(LIMIT + 1)
            if status != 200 or len(rules) > LIMIT or b"<html" in rules.lower():
                return {**receipt, "error": "Unconfirmed robots policy"}
            parser = RobotFileParser()
            parser.parse(rules.decode("utf-8-sig").splitlines())
            policy[host] = parser
        parser = policy[host]
        if (
            not parser
            or not parser.can_fetch(AGENT, url)
            or parser.crawl_delay(AGENT)
            or parser.request_rate(AGENT)
        ):
            return {**receipt, "error": "Blocked or requires separate scheduling"}
        status, headers, body = direct(url)
        receipt.update(http_status=status, final_url=url)
        if status != 200 or not 0 < len(body) <= LIMIT:
            policy[host] = None
            return {**receipt, "error": "Rejected status, redirect or response size"}
        receipt.update(content_type=headers.get("content-type"))
        if commit := headers.get("x-repo-commit"):
            receipt["repository_revision"] = commit
    except (OSError, HTTPException, ValueError, EOFError) as exc:
        policy[host] = None
        return {**receipt, "error": str(exc)}
    digest = sha256(body)
    target = archive / (digest + ".raw")
    try:
        with target.open("xb") as output:
            output.write(body)
    except FileExistsError:
        pass
    if target.read_bytes() != body:
        raise IntegrityFailure(f"Evidence hash mismatch: {key}")
    return {**receipt, "sha256": digest, "bytes": len(body)}


def observe(
    source_list: Path, archive: Path, ledger: Path, *, prior: Path | None = None, execute: bool = False
) -> dict[str, Any]:
    targets = read_object(source_list)
    if (
        not targets
        or len(targets) > 30
        or any(
            not isinstance(url, str) or not url.startswith("https://") or source_url(url) != url
            for url in targets.values()
        )
    ):
        raise ValueError("Provide 1 to 30 explicit public HTTPS document targets")
    previous = read_object(prior) if prior is not None else {}

    def process() -> dict[str, Any]:
        saved = read_object(ledger) if ledger.exists() else {}
        selected = {}
        policy: dict[str, Any] = {}
        for key, url in targets.items():
            row = saved.get(key) or previous.get(key)
            if row and row["url"] != url:
                raise ValueError(f"Source target changed for an existing receipt key: {key}")
            if row and row.get("sha256"):
                digest = row["sha256"]
                if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise IntegrityFailure(f"Invalid evidence fingerprint: {key}")
                body = (archive / (digest + ".raw")).read_bytes()
                if sha256(body) != digest or len(body) != row["bytes"]:
                    raise IntegrityFailure(f"Evidence hash mismatch: {key}")
            if row is None and execute:
                row = capture(key, url, archive, policy=policy)
                saved[key] = row
                save_json(ledger, saved, replace=True)
            if execute and row is not None:
                record_observation(key, row)
            selected[key] = row if row is not None else {"key": key, "url": url, "status": "pending"}
        return {"ok": True, "execute": execute, "observations": selected}

    if not execute:
        return process()
    with FileLock(str(ledger.with_name("." + ledger.name + ".lock")), timeout=20):
        archive.mkdir(parents=True, exist_ok=True)
        return process()
