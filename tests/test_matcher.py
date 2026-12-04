"""Ground truth worked out by hand from the sandbox snapshot."""
from collections import defaultdict

import pytest

from bhsync.matcher import build_proposals
from bhsync.scraper import scrape

from .conftest import SITE, load

PARENT = "0015QAPLGS3FVYEEEM"  # Bellhaven Senior Living (Parent Account)


@pytest.fixture(scope="module")
def result():
    from .conftest import site_fetcher
    locs = scrape(SITE, site_fetcher()).locations
    return build_proposals(locs, load("crm_accounts.json"), load("crm_contacts.json"), PARENT)


@pytest.fixture(scope="module")
def by_account(result):
    out = defaultdict(dict)
    for p in result.proposals:
        for a in p.actions:
            if a["op"] == "update":
                out[a["account_id"]][p.kind] = a["set"]
    return out


def test_outcome_counts(result):
    outcomes = defaultdict(list)
    for m in result.matches:
        outcomes[m.outcome].append(m.location.name)
    assert sorted(outcomes["new"]) == ["Amberly Manor", "Bellhaven at Union Square",
                                       "Bellhaven of Batavia", "Bellhaven of Carlisle"]
    assert len(outcomes["ok"]) == 12


def test_chow_when_revenue_and_open_ar(result, by_account):
    chows = {p.account_ids[0]: p for p in result.proposals if p.kind == "chow"}
    # Tiffin and Marietta sit under Cedar Trail with revenue AND open AR
    assert set(chows) == {"001U6RW32TY0WSXZZB", "001A34WFSUYHCRBLFT"}
    for p in chows.values():
        create, link = p.actions
        assert create["op"] == "create" and create["fields"]["parent_id"] == PARENT
        assert link["set"] == {"chow_current_account": "$new"}
    # the old accounts get nothing else: no rename, no re-parent, no field fixes
    for old in chows:
        assert set(by_account[old]) == {"chow"}


def test_direct_reparent_when_no_open_ar(by_account):
    assert by_account["001LGFPBJY4N9MB6KL"]["reparent"] == {"parent_id": PARENT}  # Lima: revenue, AR = 0
    assert by_account["001UKEFGADQ8YCZ4YM"]["reparent"] == {"parent_id": PARENT}  # Findlay: orphan, homepage-only
    assert by_account["001H1JMVZWP46D5VUF"]["reparent"] == {"parent_id": PARENT}  # Cedar Trail of Zanesville
    assert by_account["001H1JMVZWP46D5VUF"]["rename"] == {"name": "Bellhaven of Zanesville"}


def test_outdated_names(by_account):
    assert by_account["001RJU1X4NBWC1Q0G7"]["rename"] == {"name": "Bellhaven of Chagrin Falls"}
    assert by_account["0017MN2JYAJBDS8WQZ"]["rename"] == {"name": "Bellhaven Willow Creek"}
    assert by_account["0013NUZQHQUEZ8DXEG"]["rename"] == {"name": "Bellhaven of Chesterton"}


def test_duplicates_point_at_a_single_survivor(result):
    dups = {p.actions[0]["account_id"]: p.actions[0]["set"]["duplicate_of_account"]
            for p in result.proposals if p.kind == "duplicate"}
    assert dups["001JD2MWRA74LTSN24"] == "001UELXDAKFRKB8932"  # Harborview Port Clinton -> Bellhaven Port Clinton
    assert dups["001BLYF02K97SZLZHH"] == "001CVBBCSDM7YHN220"  # Harborview Shores of Erie
    assert dups["0011AB44D05WLA9HTX"] == dups["00159PL81N38KM4FHM"] == "001U1750VLVJAGG1S5"  # Monroe x2
    assert dups["001QU150PM4Z15UA71"] == "001EGU7BMJ942ZTRE6"  # Owosso: survivor has matching phone + admin contact
    kettering = {"0016KTS1UAWBRXS09J", "001B7XZAA3AFALS9GP", "001WR41PYNWXCAE2X4"}
    k_losers = kettering & set(dups)
    assert len(k_losers) == 2 and len({dups[k] for k in k_losers}) == 1
    survivor = (kettering - k_losers).pop()
    assert dups[next(iter(k_losers))] == survivor


def test_traps_are_not_matched(result):
    matched = {a["account_id"] for m in result.matches for a in [c.account for c in m.candidates]}
    assert "001GNU41AVXZRLLJ9P" not in matched  # Union Square Senior Living: same city, different street
    assert "0015D74ZLRY810RGY5" not in matched  # Amberly Manor, Colorado Springs
    assert "0019M1Z45PGV2DJ971" not in matched  # Maplewood Senior Care Center


def test_unlisted_bellhaven_accounts(result, by_account):
    # Sandusky was sold to Millstone (same address) and has open AR -> CHOW link to the existing account
    assert by_account["001SXSF4ELF0Z2LGDM"] == {"chow_link": {"chow_current_account": "0017JP8Z1UQ763BVK3"}}
    flagged = {p.account_ids[0] for p in result.proposals if p.kind == "flag_not_on_site"}
    assert flagged == {"00116ETS45BL7DTQP7", "0016PVXH4B25HWR7QE"}  # Alliance, Coldwater


def test_field_fixes(by_account):
    assert by_account["001NXP9X46CWEPSLSV"]["fix_fields"] == {"billing_street": "3156 W Prospect Rd"}  # PO Box
    assert by_account["001CF3LDWVRGL09P4F"]["fix_fields"] == {"billing_zip": "45662"}  # transposed zip


def test_proposal_keys_are_unique_and_stable(result):
    keys = [p.key for p in result.proposals]
    assert len(keys) == len(set(keys))
    from .conftest import site_fetcher
    again = build_proposals(scrape(SITE, site_fetcher()).locations, load("crm_accounts.json"),
                            load("crm_contacts.json"), PARENT)
    assert sorted(keys) == sorted(p.key for p in again.proposals)
