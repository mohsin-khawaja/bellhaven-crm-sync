from bhsync.app import create_app
from bhsync.pipeline import run_pipeline


def make_client(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    app = create_app(cfg, store, crm, run_fn=lambda: run_pipeline(cfg, store, crm, fetch))
    return app.test_client()


def test_review_flow(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)

    page = client.get("/").get_data(as_text=True)
    assert "CHOW" in page and "Careful review" in page and "Approve selected" in page
    assert client.get("/matches").status_code == 200

    pending = store.list("pending")
    reparent = next(p for p in pending if p["kind"] == "reparent")
    flag = next(p for p in pending if p["kind"] == "flag_not_on_site")
    chow = next(p for p in pending if p["kind"] == "chow")
    assert "Planned API calls" in client.get(f"/proposals/{reparent['id']}").get_data(as_text=True)
    panel = client.get(f"/proposals/{chow['id']}/panel").get_data(as_text=True)
    assert "Billing SOP check" in panel and "Approve &amp; write to CRM" in panel and "<html" not in panel

    client.post(f"/proposals/{reparent['id']}/approve", data={"comment": "looks right"})
    client.post(f"/proposals/{flag['id']}/reject", data={"comment": "not sure"})
    assert store.get(reparent["id"])["status"] == "applied"
    assert store.get(flag["id"])["status"] == "rejected"
    assert len(crm.writes) == 1  # only the approved one wrote

    resp = client.post("/run", follow_redirects=True)
    assert "already decided" in resp.get_data(as_text=True)
    assert store.get(flag["id"])["status"] == "rejected"  # the re-run did not resurrect it

    client.post(f"/proposals/{flag['id']}/reopen")  # but a human can
    assert store.get(flag["id"])["status"] == "pending"


def test_queue_is_ordered_by_review_lane(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)
    page = client.get("/").get_data(as_text=True)
    first_careful = page.index('data-lane="careful"')
    assert first_careful < page.index('data-lane="standard"') < page.index('data-lane="quick"')
    assert page.rfind('data-lane="careful"') < page.index('data-lane="standard"')


def test_preflight_is_read_only(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)
    rename = next(p for p in store.list("pending") if p["kind"] == "rename")
    assert client.get(f"/proposals/{rename['id']}/preflight").get_json()["state"] == "current"

    # Someone edits the account in the CRM after the run: the check says so, and still writes nothing.
    acct_id = rename["actions"][0]["account_id"]
    crm.accounts[acct_id]["name"] = "Edited by hand"
    res = client.get(f"/proposals/{rename['id']}/preflight").get_json()
    assert res["state"] == "changed" and "changed since this was proposed" in res["message"]
    assert store.get(rename["id"])["status"] == "pending"
    assert crm.writes == []


def test_batch_needs_confirmation_and_applies_each(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)
    cosmetic = [p for p in store.list("pending") if "(cosmetic)" in p["title"]]
    assert len(cosmetic) >= 2
    ids = [str(p["id"]) for p in cosmetic[:2]]

    client.post("/batch", data={"action": "approve", "ids": ids})  # no confirm=yes
    assert crm.writes == [] and all(store.get(int(i))["status"] == "pending" for i in ids)

    resp = client.post("/batch", data={"action": "approve", "ids": ids, "confirm": "yes", "comment": "batch"},
                       follow_redirects=True)
    assert "Batch: 2 of 2 applied." in resp.get_data(as_text=True)
    assert len(crm.writes) == 2
    assert all(store.get(int(i))["decision_comment"] == "batch" for i in ids)

    # Already-decided ids in a later batch are reported, not re-applied.
    resp = client.post("/batch", data={"action": "reject", "ids": ids, "confirm": "yes"}, follow_redirects=True)
    assert "0 of 2 rejected" in resp.get_data(as_text=True)
    assert all(store.get(int(i))["status"] == "applied" for i in ids)


def test_redirects_stay_on_site(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)
    flag = next(p for p in store.list("pending") if p["kind"] == "flag_not_on_site")
    resp = client.post(f"/proposals/{flag['id']}/reject", data={"next": "//evil.example/"})
    assert resp.headers["Location"] == "/"
    flag2 = [p for p in store.list("pending") if p["kind"] == "flag_not_on_site"][0]
    resp = client.post(f"/proposals/{flag2['id']}/reject", data={"next": "/?status=pending&open=3"})
    assert resp.headers["Location"] == "/?status=pending&open=3"


def test_export_and_activity(cfg, store, crm, fetch):
    client = make_client(cfg, store, crm, fetch)
    csv_text = client.get("/export.csv?status=pending&lane=quick").get_data(as_text=True)
    lines = csv_text.strip().splitlines()
    assert lines[0].startswith("id,status,lane,review_points,kind")
    assert len(lines) == 1 + sum(1 for p in store.list("pending") if "(cosmetic)" in p["title"])
    assert all(",Quick check," in line for line in lines[1:])

    pid = store.list("pending")[0]["id"]
    client.post(f"/proposals/{pid}/reject", data={"comment": "audit me"})
    activity = client.get("/activity").get_data(as_text=True)
    assert "audit me" in activity and "Rejected" in activity


def test_parallel_requests_share_the_ledger_safely(cfg, store, crm, fetch):
    """The CRM checks run three at a time; one sqlite3 connection must survive concurrent use."""
    from concurrent.futures import ThreadPoolExecutor

    make_client(cfg, store, crm, fetch)
    app = create_app(cfg, store, crm)
    ids = [p["id"] for p in store.list("pending")] * 4

    def check(pid):
        with app.test_client() as c:
            return c.get(f"/proposals/{pid}/preflight").status_code, c.get("/").status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check, ids))
    assert results == [(200, 200)] * len(ids)
    assert crm.writes == []
