"""docs/first_run_history.json must agree with the matcher and with docs/RUN_LOG.md, and import cleanly."""
import json
import re
from pathlib import Path

from bhsync.app import create_app
from bhsync.config import DEFAULT_SITE
from bhsync.history import DEFAULT_HISTORY, import_history
from bhsync.pipeline import run_pipeline

from .conftest import SITE

RUN_LOG = Path(__file__).parent.parent / "docs" / "RUN_LOG.md"


def run_log_rows():
    rows = []
    for line in RUN_LOG.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*(\d+)\s*\|\s*(\w+)\s*\|\s*(.+?)\s*\|\s*(\w+)\s*\|\s*(\S*)\s*\|", line)
        if m:
            rows.append(dict(zip(("number", "kind", "title", "status", "created_id"), m.groups())))
    return rows


def history():
    return json.loads(DEFAULT_HISTORY.read_text(encoding="utf-8"))


def undated(value):
    """CRM notes carry the run date ("[bhsync 2026-12-09] ..."); compare everything but the date."""
    return json.loads(re.sub(r"\[bhsync \d{4}-\d{2}-\d{2}\]", "[bhsync DATE]", json.dumps(value)))


def test_history_is_the_matchers_output_on_the_pre_run_snapshot(cfg, store, crm, fetch):
    run_pipeline(cfg, store, crm, fetch)
    generated = {p["key"]: p for p in store.list("pending")}
    assert len(generated) == 31
    for r in history()["proposals"]:
        g = json.loads(json.dumps(generated[r["key"]]).replace(SITE, DEFAULT_SITE))  # fixture site -> real site
        for field in ("kind", "title", "summary", "confidence", "account_ids", "actions", "changes", "evidence"):
            assert undated(r[field]) == undated(g[field]), (r["title"], field)


def test_history_matches_run_log():
    rows = run_log_rows()
    assert len(rows) == 31
    applied = {(row["title"], row["created_id"]) for row in rows if row["status"] == "applied"}
    assert len(applied) == 29
    assert {(r["title"], r["created_id"]) for r in history()["proposals"]} == applied


def test_import_is_idempotent_and_suppresses_reproposals(cfg, store, crm, fetch):
    assert import_history(store) == {"imported": 29, "already_present": 0}
    assert import_history(store) == {"imported": 0, "already_present": 29}
    assert len(store.list("applied")) == 29

    # Against the pre-run snapshot the matcher regenerates all 31; the 29 imported ones count as decided.
    summary = run_pipeline(cfg, store, crm, fetch)
    assert summary.stats["suppressed_decided"] == 29
    assert summary.stats["new"] == 2
    assert sorted(p["kind"] for p in store.list("pending")) == ["rename", "reparent"]
    assert crm.writes == []


def test_imported_cards_render(cfg, store, crm):
    import_history(store)
    client = create_app(cfg, store, crm).test_client()
    page = client.get("/?status=applied").get_data(as_text=True)
    assert "Imported from docs/RUN_LOG.md" in page and "Approve &amp; write" not in page
    pid = store.list("applied")[0]["id"]
    detail = client.get(f"/proposals/{pid}").get_data(as_text=True)
    assert "imported (decided outside this ledger)" in detail and "run #None" not in detail
