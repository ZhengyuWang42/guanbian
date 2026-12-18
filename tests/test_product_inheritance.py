from copy import deepcopy

import pytest

from juya.curation_baseline import IntegrityFailure, check_inheritance


def edition():
    return dict(
        product_history=dict(products={}, families={}, tracks=[], official_links={}),
        presentation=dict(products=[]),
        history_preview={},
        knowledge={},
    )


def register(state, key):
    p = state["product_history"]
    url = "https://example.org/" + key
    p["products"][key] = dict(
        id=key, family=key, anchor=key, track=key, organization="A", sources=[dict(url=url)]
    )
    p["families"][key] = dict(organization="A")
    p["tracks"].append(dict(id=key, organization="A"))
    p["official_links"][key] = dict(homepage=url)
    state["presentation"]["products"].append(key)


def test_product_registration():
    old = edition()
    register(old, "a")
    new = deepcopy(old)
    register(new, "b")
    check_inheritance(old, new)
    for damage in (
        lambda p: p["tracks"].pop(),
        lambda p: p["products"]["a"].update(organization="B"),
        lambda p: p["products"]["b"].pop("sources"),
        lambda p: p["official_links"]["b"].update(homepage="https://example.org/a"),
        lambda p: p["families"]["b"].update(organization="B"),
        lambda p: p["families"].update(c={}),
        lambda p: p["products"]["b"].update(anchor="a", track="a"),
    ):
        broken = deepcopy(new)
        damage(broken["product_history"])
        with pytest.raises(IntegrityFailure):
            check_inheritance(old, broken)
    new["presentation"]["products"].pop()
    with pytest.raises(IntegrityFailure):
        check_inheritance(old, new)
