from bhsync.scraper import scrape

from .conftest import SITE


def test_scrapes_every_location_including_ones_outside_the_directory(fetch):
    res = scrape(SITE, fetch)
    assert not res.errors
    assert len(res.locations) == 35
    assert res.directory_count_claimed == 34
    hidden = [l.name for l in res.locations if not l.in_directory]
    assert hidden == ["Bellhaven Meadows of Findlay"]


def test_parses_detail_fields(fetch):
    locs = {l.slug: l for l in scrape(SITE, fetch).locations}
    erie = locs["bellhaven-shores-of-erie"]
    assert (erie.street, erie.city, erie.state, erie.zip) == ("4930 W Lake Rd", "Erie", "PA", "16505")
    assert erie.care_offerings == ["Assisted Living", "Memory Support"]
    assert erie.care_types == ["Assisted Living", "Memory Care"]
    grove = locs["bellhaven-rehabilitation-nursing-of-grove-city"]
    assert grove.name == "Bellhaven Rehabilitation & Nursing of Grove City"  # entities decoded


def test_broken_detail_page_is_reported_not_silently_dropped(fetch):
    def flaky(url):
        if url.endswith("/communities/bellhaven-of-tiffin"):
            raise RuntimeError("503")
        return fetch(url)

    res = scrape(SITE, flaky)
    assert len(res.locations) == 34
    assert any("bellhaven-of-tiffin" in e for e in res.errors)
