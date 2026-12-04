from bhsync.app import create_app
from bhsync.pipeline import run_pipeline


def test_review_flow(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    app = create_app(cfg, store, crm, run_fn=lambda: run_pipeline(cfg, store, crm, fetch))
    client = app.test_client()

    page = client.get("/").get_data(as_text=True)
    assert "CHOW" in page and "Billing SOP check" in page and "Approve" in page
    assert client.get("/matches").status_code == 200

    pending = store.list("pending")
    reparent = next(p for p in pending if p["kind"] == "reparent")
    flag = next(p for p in pending if p["kind"] == "flag_not_on_site")
    assert "Planned API calls" in client.get(f"/proposals/{reparent['id']}").get_data(as_text=True)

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
