from juya.atlas_delivery import recent_nodes
from juya.source_index import SourceFilters, source_page


def test_recent_nodes_keep_roles_and_skip_unsupported_dates():
    def node(day, role="announcement"):
        return dict(
            time=dict(precision="day", value=day, role=role), sources=[{"url": "https://example.org"}]
        )

    old = node("2025-01-01")
    first = node("2026-01-02")
    second = node("2026-01-02", "observation")
    rows = [first, old, second, {"time": None}, dict(second, sources=[])]
    assert recent_nodes(rows) == [second, first]
    assert rows[0] is first


def test_source_sort_precedes_pagination_and_respects_role():
    def row(key, day, seen):
        return dict(
            id=key,
            kind="report",
            dates=[
                dict(role="issue", start=day, precision="day"),
                dict(role="observation", start=seen, precision="day"),
            ],
        )

    a, b = row("a", "2025-01-01", "2026-01-02"), row("b", "2026-01-01", "2026-01-01")
    missing = dict(id="c", kind="report", dates=[])
    index = {"items": [missing, a, b]}
    assert source_page(index, SourceFilters(limit=1))["items"] == [b]
    assert source_page(index, SourceFilters(offset=1))["items"] == [a, missing]
    assert source_page(index, SourceFilters(date_role="observation"))["items"] == [a, b, missing]
    assert index["items"][0] is missing
