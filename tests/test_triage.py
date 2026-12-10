from bhsync.pipeline import run_pipeline
from bhsync.triage import assess


def by_title(store, fragment):
    return next(p for p in store.list() if fragment in p["title"])


def test_lanes_on_the_sandbox_snapshot(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)

    cosmetic = assess(by_title(store, "Sycamore Ridge"))
    assert cosmetic.lane == "quick" and cosmetic.points == 0 and not cosmetic.creates

    reparent = assess(by_title(store, "Bellhaven Crossings of Lima"))
    assert reparent.lane == "standard"
    assert any("$47,000 billing history" in r.text for r in reparent.reasons)

    chow = assess(by_title(store, "CHOW: 'Bellhaven of Marietta'"))
    assert chow.lane == "careful" and chow.creates and chow.open_ar == 3800 and chow.writes == 2

    findlay = assess(by_title(store, "Bellhaven Meadows of Findlay"))
    assert findlay.lane == "careful"
    assert any("outside the community directory" in r.text for r in findlay.reasons)

    zip_fix = assess(by_title(store, "billing_zip"))
    assert any(r.text == "Address signal disagrees: Zip" for r in zip_fix.reasons)


def test_points_add_up_and_are_deterministic(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    for p in store.list():
        a, b = assess(p), assess(p)
        assert a == b
        assert a.points == sum(r.points for r in a.reasons)
        assert a.lane == ("careful" if a.points >= 4 else "standard" if a.points >= 2 else "quick")


def test_substantive_rename_is_not_a_quick_check(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    assert assess(by_title(store, "Riverbend Manor Care Center")).lane == "standard"
