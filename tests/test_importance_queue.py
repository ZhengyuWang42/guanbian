import json
from datetime import date

import pytest

from juya import importance_queue as queue
from juya.source_index import SourceFilters, source_page


def test_review_reopens_and_checks_public_links(tmp_path, monkeypatch):
    journal = tmp_path / "log"
    decisions = tmp_path / "decisions"
    monkeypatch.setattr(queue, "LEDGER", journal)
    monkeypatch.setattr(queue, "DECISIONS", decisions)
    key = "important-demo"
    failure = dict(url="https://example.org/demo", observed_at="2026-01-01", http_status=308)
    queue.record_observation("ordinary", failure)
    assert not journal.exists()
    for _ in range(2):
        queue.record_observation(key, failure)
    assert len(queue.rows(journal)) == 1
    (item,) = queue.pending()
    assert item["state"] == "network_failed"
    today = date(2026, 1, 2)
    with pytest.raises(ValueError, match="needs review"):
        queue.check_followups({}, {}, today)

    def decide(**fields):
        with decisions.open("a", encoding="utf8") as stream:
            stream.write(json.dumps({**queue.review()[0], "reason": "Reviewed", **fields}) + "\n")

    decide(defer_until="2026-01-02")
    queue.check_followups({}, {}, today)
    assert queue.pending()
    with pytest.raises(ValueError):
        queue.check_followups({}, {}, date(2026, 1, 3))
    decide(state="ordinary")
    assert not queue.pending()
    queue.record_observation(key, dict(failure, http_status=200, sha256="a" * 64))
    assert queue.pending()[0]["state"] == "evidence_pending"
    decide(state="included", domain="product", milestone="demo", nodes=["demo"])
    source = dict(
        id="s",
        url=failure["url"],
        atlas_links=[dict(path="/products/a?update=demo", title="Demo feature")],
        title="Company",
        kind="curated",
        category="",
        publisher="",
        host="",
        topics=[],
        dates=[],
    )
    assert source_page(dict(items=[source]), SourceFilters(q="feature"))["total"] == 1
    data = dict(
        products=dict(product_history=dict(items=[dict(id="demo")])),
        sources=dict(items=[source]),
        start=dict(presentation=dict(stars=dict(product=dict(demo="Reason")))),
    )

    def check():
        queue.check_followups(
            {k: json.dumps(dict(data=v)).encode() for k, v in data.items()},
            dict(shards={k: k for k in data}),
            today,
        )

    check()
    source["atlas_links"] = []
    with pytest.raises(ValueError, match="Missing public"):
        check()
