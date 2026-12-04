"""Local review app. Every CRM write happens behind an explicit Approve click."""
from __future__ import annotations

import getpass
import os

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from .config import Config
from .crm import CRMClient
from .executor import apply_proposal, reject_proposal
from .proposals import KINDS
from .store import Store

KIND_ORDER = ["chow", "chow_link", "reparent", "duplicate", "rename", "fix_fields", "create",
              "flag_not_on_site", "reactivate"]
TABS = [("pending", "Pending"), ("applied", "Applied"), ("rejected", "Rejected"),
        ("failed", "Failed"), ("stale", "Stale"), ("obsolete", "Obsolete"), ("all", "All")]


def create_app(cfg: Config, store: Store, crm: CRMClient | None = None, run_fn=None) -> Flask:
    app = Flask(__name__)
    app.secret_key = os.urandom(16)
    crm = crm or CRMClient(cfg.api_url, cfg.api_token)
    reviewer = os.environ.get("BHSYNC_REVIEWER") or getpass.getuser()

    @app.context_processor
    def helpers():
        return {
            "kinds": KINDS,
            "crm_url": lambda account_id: f"{cfg.crm_browser_url}/{account_id}" if account_id else cfg.crm_browser_url,
            "site_url": cfg.site_url,
            "reviewer": reviewer,
            "money": lambda v: f"${float(v or 0):,.0f}",
        }

    def sort_key(p):
        order = KIND_ORDER.index(p["kind"]) if p["kind"] in KIND_ORDER else 99
        return (order, "(cosmetic)" in p["title"], p["id"])

    @app.get("/")
    def index():
        tab = request.args.get("status", "pending")
        kind = request.args.get("kind", "")
        proposals = store.list(None if tab == "all" else tab)
        if kind:
            proposals = [p for p in proposals if p["kind"] == kind]
        proposals.sort(key=sort_key)
        kind_counts: dict[str, int] = {}
        for p in store.list(None if tab == "all" else tab):
            kind_counts[p["kind"]] = kind_counts.get(p["kind"], 0) + 1
        return render_template("index.html", proposals=proposals, tab=tab, tabs=TABS, kind=kind,
                               kind_counts=kind_counts, counts=store.counts(), last_run=store.last_run())

    @app.get("/proposals/<int:pid>")
    def proposal(pid: int):
        p = store.get(pid)
        if p is None:
            abort(404)
        return render_template("proposal.html", p=p, events=store.events(pid), last_run=store.last_run())

    @app.post("/proposals/<int:pid>/approve")
    def approve(pid: int):
        res = apply_proposal(crm, store, pid, reviewer=reviewer, comment=request.form.get("comment", ""))
        flash(f"#{pid}: {res['message']}", "ok" if res["status"] == "applied" else "error")
        return redirect(request.form.get("next") or url_for("index"))

    @app.post("/proposals/<int:pid>/reject")
    def reject(pid: int):
        res = reject_proposal(store, pid, reviewer=reviewer, comment=request.form.get("comment", ""))
        flash(f"#{pid}: {res['message']}", "ok" if res["status"] == "rejected" else "error")
        return redirect(request.form.get("next") or url_for("index"))

    @app.post("/proposals/<int:pid>/reopen")
    def reopen(pid: int):
        ok = store.reopen(pid, reviewer=reviewer)
        flash(f"#{pid}: reopened; it is pending again." if ok else f"#{pid}: only rejected proposals can be reopened.",
              "ok" if ok else "error")
        return redirect(request.form.get("next") or url_for("index", status="rejected"))

    @app.get("/matches")
    def matches():
        run = store.last_ok_run()
        return render_template("matches.html", run=run, rows=(run or {}).get("matches", []), last_run=store.last_run())

    @app.post("/run")
    def run():
        from .pipeline import run_pipeline
        try:
            summary = (run_fn or (lambda: run_pipeline(cfg, store, crm)))()
            s = summary.stats
            flash(f"Run #{summary.run_id}: {s['locations_scraped']} locations, {s['proposals_generated']} proposals "
                  f"({s['new']} new, {s['refreshed']} still pending, {s['suppressed_decided']} already decided, "
                  f"{s['obsoleted']} obsoleted).", "ok")
        except Exception as exc:  # noqa: BLE001
            flash(f"Run failed: {exc}", "error")
        return redirect(url_for("index"))

    return app
