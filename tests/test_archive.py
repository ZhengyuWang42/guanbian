import hashlib
import sqlite3
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from juya.archive import Archive, coverage, locked, observations, put_raw, raw_path, sha256, verify
from juya.backup import backup, restore
from juya.sources import SOURCES, resolve
from juya.sync import FetchError, check_url, sync

BODY = (Path(__file__).parent / "fixtures" / "sample.md").read_bytes()


def offline(root, handler):
    return sync(
        root,
        "official",
        "2026-06-18",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        url_guard=lambda _: None,
    )


def ok(request):
    return httpx.Response(200, content=BODY, headers={"content-type": "text/markdown"})


def test_hash_and_duplicate_bytes(tmp_path):
    assert sha256(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    digest, new = put_raw(tmp_path, BODY)
    assert new
    path = raw_path(tmp_path, digest)
    before = path.stat().st_mtime_ns
    assert put_raw(tmp_path, BODY) == (digest, False)
    assert path.stat().st_mtime_ns == before
    assert path.read_bytes() == BODY


def test_repeat_sync_retains_observations_not_duplicate_versions(tmp_path):
    first = offline(tmp_path, ok)
    second = offline(tmp_path, ok)
    assert first["status"] == "stored"
    assert second["status"] == "unchanged"
    assert second["new_file"] is False
    assert first["version_id"] == second["version_id"]
    assert verify(tmp_path)["counts"] == {
        "sources": 1,
        "issues": 1,
        "artifacts": 1,
        "versions": 1,
        "fetches": 2,
    }
    assert len({row["started_at"] for row in observations(tmp_path)}) == 2


def test_changed_upstream_preserves_both_versions(tmp_path):
    first = offline(tmp_path, ok)
    second = offline(tmp_path, lambda req: httpx.Response(200, content=BODY + b"\nchanged\n"))
    assert first["sha256"] != second["sha256"]
    assert raw_path(tmp_path, first["sha256"]).read_bytes() == BODY
    assert verify(tmp_path)["counts"]["versions"] == 2
    assert verify(tmp_path)["counts"]["issues"] == 1


def test_shared_content_keeps_distinct_source_provenance(tmp_path):
    with locked(tmp_path, create=True):
        archive = Archive(tmp_path)
        try:
            target = resolve("official", "2026-06-18")
            for number, source in enumerate(SOURCES.values()):
                candidate = replace(target, source=source, url=source.homepage)
                observation = archive.start(candidate, f"test-{number}", 1)
                archive.accept(candidate, observation, BODY, {})
        finally:
            archive.close()
    report = verify(tmp_path)
    assert report["ok"]
    assert report["counts"] == {"sources": 2, "issues": 1, "artifacts": 1, "versions": 2, "fetches": 2}
    assert {row["quality"] for row in coverage(tmp_path)["versions"]} == {"ORIGINAL", "UNVERIFIED"}


@pytest.mark.parametrize("status", [403, 404, 412, 302])
def test_http_rejection_is_not_retried_or_archived(tmp_path, status):
    with pytest.raises(FetchError, match=str(status)):
        offline(tmp_path, lambda req: httpx.Response(status))
    assert verify(tmp_path)["counts"]["artifacts"] == 0
    assert len(observations(tmp_path)) == 1
    assert observations(tmp_path)[0]["http_status"] == status


def test_retry_transient_then_success(tmp_path):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise httpx.ReadTimeout("offline timeout", request=request)
        return ok(request)

    offline(tmp_path, handler)
    assert [row["status"] for row in observations(tmp_path)] == ["failed", "failed", "stored"]
    assert verify(tmp_path)["counts"]["artifacts"] == 1


def test_retry_exhaustion(tmp_path):
    with pytest.raises(FetchError, match="503"):
        offline(tmp_path, lambda req: httpx.Response(503))
    assert len(observations(tmp_path)) == 3
    assert verify(tmp_path)["counts"]["issues"] == 0


def test_long_retry_after_defers_without_hammering(tmp_path):
    with pytest.raises(FetchError, match="retry deferred"):
        offline(tmp_path, lambda req: httpx.Response(429, headers={"retry-after": "120"}))
    assert len(observations(tmp_path)) == 1


def test_interrupted_stream_never_publishes_partial_bytes(tmp_path):
    class BrokenStream(httpx.SyncByteStream):
        def __iter__(self):
            yield BODY[:30]
            raise httpx.ReadError("stream interrupted")

    with pytest.raises(FetchError):
        offline(tmp_path, lambda req: httpx.Response(200, stream=BrokenStream()))
    assert verify(tmp_path)["counts"]["artifacts"] == 0
    assert list((tmp_path / "raw").glob("*/*")) == []
    assert offline(tmp_path, ok)["status"] == "stored"


def test_keyboard_interrupt_and_stale_observation(tmp_path):
    def stop(request):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        offline(tmp_path, stop)
    assert observations(tmp_path)[0]["status"] == "interrupted"
    with locked(tmp_path):
        archive = Archive(tmp_path)
        archive.start(resolve("official", "2026-06-18"), "killed-process", 1)
        archive.close()
    assert not verify(tmp_path)["ok"]
    offline(tmp_path, ok)
    assert [row["status"] for row in observations(tmp_path)] == ["interrupted", "interrupted", "stored"]


@pytest.mark.parametrize("body", [b"", b"<html>2026-06-18</html>", b"# 2026-06-19 wrong date", b"\xff"])
def test_invalid_body_does_not_create_issue(tmp_path, body):
    with pytest.raises(FetchError):
        offline(tmp_path, lambda req: httpx.Response(200, content=body))
    assert verify(tmp_path)["counts"]["issues"] == 0


def test_corruption_detected_and_never_overwritten(tmp_path):
    result = offline(tmp_path, ok)
    path = raw_path(tmp_path, result["sha256"])
    path.write_bytes(b"corrupt")
    assert not verify(tmp_path)["ok"]
    with pytest.raises(FetchError, match="refusing overwrite"):
        offline(tmp_path, ok)
    assert path.read_bytes() == b"corrupt"
    with pytest.raises(ValueError, match="damaged"):
        backup(tmp_path, tmp_path.parent / "bad-backup")


def test_backup_restore_all_bytes_and_records(tmp_path):
    original, snapshot, restored = [tmp_path / name for name in ("original", "snapshot", "restored")]
    offline(original, ok)
    offline(original, ok)
    before = observations(original)
    assert backup(original, snapshot)["ok"]
    assert restore(snapshot, restored)["ok"]
    assert verify(original) == verify(restored)
    assert coverage(original) == coverage(restored)
    assert observations(restored) == before
    for row in coverage(restored)["versions"]:
        assert hashlib.sha256(raw_path(restored, row["sha256"]).read_bytes()).hexdigest() == row["sha256"]
    with pytest.raises(ValueError, match="already exists"):
        restore(snapshot, original)
    assert observations(original) == before


def test_damaged_backup_refused_before_target_creation(tmp_path):
    original, snapshot, target = [tmp_path / name for name in ("original", "snapshot", "target")]
    item = offline(original, ok)
    backup(original, snapshot)
    raw_path(snapshot, item["sha256"]).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="checksum"):
        restore(snapshot, target)
    assert not target.exists()


def test_incomplete_restore_refused_and_manifest_paths_checked(tmp_path):
    import json

    original, snapshot, target = [tmp_path / name for name in ("original", "snapshot", "target")]
    offline(original, ok)
    backup(original, snapshot)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["../../escape"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="manifest"):
        restore(snapshot, target)
    target.mkdir()
    (target / ".restore-incomplete").touch()
    with pytest.raises(ValueError, match="Incomplete restore"):
        offline(target, ok)


def test_schema_and_database_linkage_checked(tmp_path):
    offline(tmp_path, ok)
    with sqlite3.connect(tmp_path / "atlas.sqlite3") as conn:
        conn.execute("UPDATE fetches SET source_id='missing'")
    assert not verify(tmp_path)["ok"]


@pytest.mark.parametrize("url", ["http://daily.juya.uk/a", "https://127.0.0.1/a", "https://evil.test/a"])
def test_url_allowlist(url):
    with pytest.raises(FetchError):
        check_url(url)


def test_sample_only_boundary():
    with pytest.raises(ValueError, match="M0-A"):
        resolve("official", "2026-06-19")


def test_private_dns_address_rejected(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(FetchError, match="Non-public"):
        check_url("https://daily.juya.uk/markdown/2026-06-18.md")
