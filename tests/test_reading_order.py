from copy import deepcopy

import pytest

from juya.atlas_delivery import recent_nodes
from juya.curation_baseline import IntegrityFailure, check_inheritance
from juya.milestone_maintenance import reviewed_importance
from juya.source_index import SourceFilters, source_page


def fixture():
    domains = ("model", "technology", "product")
    return dict(
        presentation=dict(
            as_of="2026-05-10", stars={d: {} for d in domains}, milestones={d: {} for d in domains}
        ),
        history_preview=dict(models=dict(items=[]), engineering=dict(timeline=[])),
        product_history=dict(items=[]),
        knowledge={},
    )


def add(atlas, domain, key, day, category="lineage"):
    url = "https://example.org/change"
    node = dict(id=key, time=dict(precision="day", value=day, role="announcement"), sources=[dict(url=url)])
    preview = atlas["history_preview"]
    rows = dict(
        product=atlas["product_history"]["items"],
        model=preview["models"]["items"],
        technology=preview["engineering"]["timeline"],
    )
    rows[domain].append(node)
    if category:
        atlas["presentation"]["stars"][domain][key] = "A new workflow"
        atlas["presentation"]["milestones"][domain][key] = dict(category=category, sources=[url])
    return node


def test_priority_window_and_no_filler():
    atlas = fixture()
    add(atlas, "technology", "old", "2026-04-09", "field")
    add(atlas, "technology", "method", "2026-04-20", "field")
    add(atlas, "model", "a", "2026-05-08")
    add(atlas, "model", "b", "2026-05-09")
    add(atlas, "model", "c", "2026-05-07")
    add(atlas, "model", "d", "2026-05-06")
    add(atlas, "product", "ordinary", "2026-05-10", None)
    add(atlas, "product", "seen", "2026-05-10")["time"]["role"] = "官网观察日"
    add(atlas, "model", "future", "2026-06-01")
    assert list(recent_nodes(atlas)) == ["method", "b", "a", "c"]
    atlas["presentation"]["as_of"] = "2026-05-25"
    assert list(recent_nodes(atlas)) == ["method", "b", "a", "c"]


def test_merge_requires_model_link_date_and_common_evidence():
    atlas = fixture()
    add(atlas, "model", "a", "2026-05-09")
    product = add(atlas, "product", "app", "2026-05-09")
    assert len(recent_nodes(atlas)) == 2
    product["product"] = dict(refs=[dict(kind="model", id="a")])
    projected = deepcopy(atlas)
    projected["product_history"]["items"][0].pop("product")
    cards = recent_nodes(projected, atlas)
    assert list(cards) == ["a"]
    assert cards["a"]["applications"][0]["id"] == "app"
    product["time"]["value"] = "2026-05-08"
    assert len(recent_nodes(atlas)) == 2
    product["time"]["value"] = "2026-05-09"
    atlas["presentation"]["milestones"]["product"]["app"]["sources"] = ["https://example.org/other"]
    assert len(recent_nodes(atlas)) == 2
    atlas["presentation"]["stars"]["model"].clear()
    assert list(recent_nodes(atlas)) == ["app"]


def test_importance_review_and_inheritance():
    old = fixture()
    atlas = deepcopy(old)
    node = add(atlas, "model", "a", "2026-05-09")
    change = dict(domain="model", node=node, observations=node["sources"])
    assert reviewed_importance([change], "v210-10") == {}
    with pytest.raises(ValueError):
        reviewed_importance([change], "v210-11")
    change["importance_review"] = dict(category="ordinary", reason="Routine")
    assert reviewed_importance([change], "v210-11") == {}
    change["importance_review"] = dict(category="lineage", reason="A new workflow")
    assert reviewed_importance([change], "v210-11")["model"]["a"]["category"] == "lineage"
    check_inheritance(old, atlas)
    bad = deepcopy(atlas)
    bad["presentation"]["stars"]["model"].clear()
    with pytest.raises(IntegrityFailure):
        check_inheritance(old, bad)
    bad = deepcopy(atlas)
    bad["presentation"]["milestones"]["model"]["a"]["sources"] = ["https://example.org/unrelated"]
    with pytest.raises(IntegrityFailure):
        check_inheritance(old, bad)
    with pytest.raises(IntegrityFailure):
        check_inheritance(atlas, bad)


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
