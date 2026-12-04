"""End-to-end against the fake CRM: run -> approve -> re-run must be quiet."""
import pytest

from bhsync.executor import apply_proposal, reject_proposal
from bhsync.pipeline import PipelineAborted, run_pipeline

from .conftest import load, site_fetcher

PARENT = "0015QAPLGS3FVYEEEM"


def test_pipeline_never_writes(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    assert crm.writes == []
    assert len(store.list("pending")) == 31


def test_approve_everything_then_rerun_proposes_nothing(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    for p in store.list("pending"):
        res = apply_proposal(crm, store, p["id"], reviewer="test")
        assert res["status"] == "applied", (p["title"], res)

    summary = run_pipeline(cfg, store, crm, fetch)
    assert summary.stats["new"] == 0
    assert summary.stats["proposals_generated"] == 0, [p["title"] for p in store.list("pending")]
    assert summary.stats["outcomes"] == {"ok": 35}

    # --- end-state spot checks ------------------------------------------------
    a = crm.accounts
    tiffin_old = a["001U6RW32TY0WSXZZB"]
    assert tiffin_old["parent_id"] != PARENT  # left under Cedar Trail for billing
    new_tiffin = a[tiffin_old["chow_current_account"]]
    assert new_tiffin["parent_id"] == PARENT and new_tiffin["name"] == "Bellhaven of Tiffin"
    original = {x["account_id"]: x for x in load("crm_accounts.json")}["001U6RW32TY0WSXZZB"]
    assert {k: v for k, v in tiffin_old.items() if k not in ("chow_current_account", "updated_at")} == \
           {k: v for k, v in original.items() if k not in ("chow_current_account", "updated_at")}

    assert a["001SXSF4ELF0Z2LGDM"]["chow_current_account"] == "0017JP8Z1UQ763BVK3"  # Sandusky -> Millstone
    assert a["001LGFPBJY4N9MB6KL"]["parent_id"] == PARENT  # Lima re-parented in place
    assert a["001JD2MWRA74LTSN24"]["status"] == "Inactive"
    assert a["001JD2MWRA74LTSN24"]["duplicate_of_account"] == "001UELXDAKFRKB8932"
    assert "[bhsync" in a["001JD2MWRA74LTSN24"]["note"]
    assert a["00116ETS45BL7DTQP7"]["status"] == "Needs Review"  # Alliance flagged
    # exactly one current (active, not superseded by a CHOW) account per website location.
    # Bellhaven of Sandusky stays Active under Bellhaven on purpose: the SOP says leave it as-is.
    current = [x for x in a.values() if x["parent_id"] == PARENT and x["status"] == "Active"
               and not x["chow_current_account"]]
    assert len(current) == 35


def test_rejected_items_are_not_reproposed(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    target = next(p for p in store.list("pending") if p["kind"] == "flag_not_on_site")
    reject_proposal(store, target["id"], reviewer="test", comment="known: under renovation")
    summary = run_pipeline(cfg, store, crm, fetch)
    assert summary.stats["suppressed_decided"] == 1
    assert summary.stats["new"] == 0
    assert store.get(target["id"])["status"] == "rejected"
    assert crm.writes == []


def test_stale_proposal_is_not_applied(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    p = next(p for p in store.list("pending") if p["kind"] == "reparent")
    acct_id = p["actions"][0]["account_id"]
    crm.accounts[acct_id]["parent_id"] = "SOMEONE_ELSE_CHANGED_IT"  # edited in the CRM after the run
    res = apply_proposal(crm, store, p["id"])
    assert res["status"] == "stale"
    assert crm.writes == []


def test_create_guard_refuses_second_copy(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    p = next(p for p in store.list("pending") if p["kind"] == "create" and "Batavia" in p["title"])
    crm.create_account(dict(p["actions"][0]["fields"]))  # someone created it by hand meanwhile
    res = apply_proposal(crm, store, p["id"])
    assert res["status"] == "stale"
    assert sum(1 for w in crm.writes if w[0] == "POST") == 1


def test_partial_chow_failure_recovers_without_duplicate_create(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    p = next(p for p in store.list("pending") if p["kind"] == "chow")
    real_update = crm.update_account

    def boom(*a, **k):
        raise RuntimeError("API down")

    crm.update_account = boom
    assert apply_proposal(crm, store, p["id"])["status"] == "failed"
    created = store.get(p["id"])["result"]["created_id"]
    assert created
    crm.update_account = real_update
    assert apply_proposal(crm, store, p["id"])["status"] == "applied"  # retry reuses the created account
    assert sum(1 for w in crm.writes if w[0] == "POST") == 1
    assert crm.accounts[p["account_ids"][0]]["chow_current_account"] == created


def test_scrape_guard_aborts_on_shrunken_site(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    pages = load("site_pages.json")
    pages["/communities?page=2"] = pages["/communities?page=3"]  # lose a whole directory page
    with pytest.raises(PipelineAborted):
        run_pipeline(cfg, store, crm, site_fetcher(pages))
    assert store.last_run()["status"] == "failed"
