"""Local review app. Every CRM write happens behind an explicit Approve click."""
from __future__ import annotations

import csv
import getpass
import io
import os
import re
from datetime import datetime, timezone

from flask import Flask, Response, abort, flash, jsonify, redirect, render_template, request, url_for

from .config import Config
from .crm import CRMClient
from .executor import StaleProposal, apply_proposal, preflight, reject_proposal
from .proposals import KINDS
from .store import FAILED, PENDING, Store
from .triage import LANES, assess, lane_counts

KIND_ORDER = ["chow", "chow_link", "reparent", "duplicate", "rename", "fix_fields", "create",
              "flag_not_on_site", "reactivate"]
# Queue tabs. "attention" groups the two states that need a human to act again: an approval that
# did not land (failed) and one the CRM moved underneath (stale).
TABS = [("pending", "Pending"), ("applied", "Applied"), ("rejected", "Rejected"),
        ("attention", "Needs attention"), ("all", "All")]
TAB_STATUSES = {"pending": {"pending"}, "applied": {"applied"}, "rejected": {"rejected"},
                "attention": {"failed", "stale"}, "all": None}
SORTS = {"priority": "Priority", "newest": "Newest first", "kind": "Kind"}
OUTCOMES = {"ok": "Clean match", "needs_fix": "Needs a change", "new": "Not in CRM"}
ACCOUNT_REF = re.compile(r"^(?P<id>[0-9A-Z]{15,18}) \((?P<name>.+)\)$")


def split_ref(value) -> tuple[str, str] | None:
    """A parent shown as "0015QAPL... (Bellhaven Senior Living)" reads better as the name over the id."""
    m = ACCOUNT_REF.match(str(value or ""))
    return (m["id"], m["name"]) if m else None


def search_text(p: dict) -> str:
    """Everything a reviewer might type to find a proposal: id, title, account names and ids, slug."""
    parts = [f"#{p['id']}", p["title"], p["summary"], p.get("location_slug") or "", p["kind"],
             KINDS.get(p["kind"], "")]
    for c in p.get("changes") or []:
        parts += [str(c.get("account_name") or ""), str(c.get("account_id") or "")]
    parts += [str(a) for a in p.get("account_ids") or []]
    return " ".join(parts).lower()


def safe_next(target: str | None, fallback: str) -> str:
    """Only follow same-site relative redirects."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return fallback


def create_app(cfg: Config, store: Store, crm: CRMClient | None = None, run_fn=None) -> Flask:
    app = Flask(__name__)
    app.secret_key = os.urandom(16)
    crm = crm or CRMClient(cfg.api_url, cfg.api_token)
    reviewer = os.environ.get("BHSYNC_REVIEWER") or getpass.getuser()

    def short_time(ts: str | None) -> str:
        return (ts or "").replace("Z", "").replace("T", " ")[:16]

    @app.context_processor
    def helpers():
        counts = store.counts()
        last_ok = store.last_ok_run()
        return {
            "kinds": KINDS,
            "lanes": LANES,
            "crm_url": lambda account_id: f"{cfg.crm_browser_url}/{account_id}" if account_id else cfg.crm_browser_url,
            "site_url": cfg.site_url,
            "reviewer": reviewer,
            "money": lambda v: f"${float(v or 0):,.0f}",
            "short_time": short_time,
            "counts": counts,
            "attention": counts.get("failed", 0) + counts.get("stale", 0),
            "last_run": store.last_run(),
            "stats": (last_ok or {}).get("stats") or {},
            "outcomes": OUTCOMES,
            "split_ref": split_ref,
        }

    def triaged(proposals: list[dict]) -> list[dict]:
        for p in proposals:
            p["triage"] = assess(p)
            p["search"] = search_text(p)
        return proposals

    def ordered(proposals: list[dict], sort: str) -> list[dict]:
        def kind_rank(p):
            return KIND_ORDER.index(p["kind"]) if p["kind"] in KIND_ORDER else 99
        if sort == "newest":
            return sorted(proposals, key=lambda p: -p["id"])
        if sort == "kind":
            return sorted(proposals, key=lambda p: (kind_rank(p), p["id"]))
        return sorted(proposals, key=lambda p: (p["triage"].order, -p["triage"].points, kind_rank(p), p["id"]))

    def proposals_for(tab: str) -> list[dict]:
        statuses = TAB_STATUSES.get(tab, {tab})
        return [p for p in store.list() if statuses is None or p["status"] in statuses]

    def filtered(proposals: list[dict], kind: str, lane: str, q: str) -> list[dict]:
        q = q.strip().lower()
        return [p for p in proposals
                if (not kind or p["kind"] == kind) and (not lane or p["triage"].lane == lane)
                and (not q or all(word in p["search"] for word in q.split()))]

    @app.get("/")
    def index():
        tab = request.args.get("status", "pending")
        sort = request.args.get("sort", "priority")
        proposals = ordered(triaged(proposals_for(tab)), sort)
        kind_counts: dict[str, int] = {}
        for p in proposals:
            kind_counts[p["kind"]] = kind_counts.get(p["kind"], 0) + 1
        return render_template(
            "index.html", proposals=proposals, tab=tab, tabs=TABS, sort=sort, sorts=SORTS,
            kind_counts=kind_counts, lane_totals=lane_counts(proposals),
            kind=request.args.get("kind", ""), lane=request.args.get("lane", ""), q=request.args.get("q", ""))

    def panel_context(pid: int) -> dict:
        p = store.get(pid)
        if p is None:
            abort(404)
        triaged([p])
        return {"p": p, "events": store.events(pid)}

    @app.get("/proposals/<int:pid>")
    def proposal(pid: int):
        return render_template("proposal.html", **panel_context(pid))

    @app.get("/proposals/<int:pid>/panel")
    def proposal_panel(pid: int):
        """The detail panel alone, loaded into the queue's side drawer."""
        return render_template("_panel.html", in_drawer=True, **panel_context(pid))

    @app.get("/proposals/<int:pid>/preflight")
    def proposal_preflight(pid: int):
        """Read-only: re-read the CRM and say whether the proposal still applies as shown.
        Runs the same check Approve runs first, but never writes and never changes the status."""
        p = store.get(pid)
        if p is None:
            abort(404)
        checked = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
        if p["status"] not in (PENDING, FAILED):
            return jsonify(id=pid, state="decided", checked_at=checked,
                           message=f"Already {p['status']}; nothing to check.")
        try:
            preflight(crm, p)
        except StaleProposal as exc:
            return jsonify(id=pid, state="changed", checked_at=checked, message=str(exc))
        except Exception as exc:  # noqa: BLE001 - network or API trouble is reported, not raised
            return jsonify(id=pid, state="error", checked_at=checked, message=f"Could not reach the CRM: {exc}")
        return jsonify(id=pid, state="current", checked_at=checked,
                       message="The CRM still holds the values shown, so Approve will apply cleanly.")

    @app.post("/proposals/<int:pid>/approve")
    def approve(pid: int):
        res = apply_proposal(crm, store, pid, reviewer=reviewer, comment=request.form.get("comment", ""))
        flash(f"#{pid}: {res['message']}", "ok" if res["status"] == "applied" else "error")
        return redirect(safe_next(request.form.get("next"), url_for("index")))

    @app.post("/proposals/<int:pid>/reject")
    def reject(pid: int):
        res = reject_proposal(store, pid, reviewer=reviewer, comment=request.form.get("comment", ""))
        flash(f"#{pid}: {res['message']}", "ok" if res["status"] == "rejected" else "error")
        return redirect(safe_next(request.form.get("next"), url_for("index")))

    @app.post("/proposals/<int:pid>/reopen")
    def reopen(pid: int):
        ok = store.reopen(pid, reviewer=reviewer)
        flash(f"#{pid}: reopened; it is pending again." if ok else f"#{pid}: only rejected proposals can be reopened.",
              "ok" if ok else "error")
        return redirect(safe_next(request.form.get("next"), url_for("index", status="rejected")))

    @app.post("/batch")
    def batch():
        """Decide several proposals in one confirmed step. Each one still goes through the same
        preflight, write and verification as a single Approve, and is logged on its own."""
        action = request.form.get("action")
        ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
        back = safe_next(request.form.get("next"), url_for("index"))
        if action not in ("approve", "reject") or not ids or request.form.get("confirm") != "yes":
            flash("Batch not run: choose proposals and confirm.", "error")
            return redirect(back)
        comment = request.form.get("comment", "")
        done, problems = 0, []
        for pid in ids:
            if action == "approve":
                res = apply_proposal(crm, store, pid, reviewer=reviewer, comment=comment)
                ok = res["status"] == "applied"
            else:
                res = reject_proposal(store, pid, reviewer=reviewer, comment=comment)
                ok = res["status"] == "rejected"
            if ok:
                done += 1
            else:
                problems.append(f"#{pid}: {res['message']}")
        verb = "applied" if action == "approve" else "rejected"
        flash(f"Batch: {done} of {len(ids)} {verb}.", "ok" if not problems else "error")
        for msg in problems:
            flash(msg, "error")
        return redirect(back)

    @app.get("/export.csv")
    def export_csv():
        tab = request.args.get("status", "pending")
        rows = filtered(ordered(triaged(proposals_for(tab)), request.args.get("sort", "priority")),
                        request.args.get("kind", ""), request.args.get("lane", ""), request.args.get("q", ""))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "status", "lane", "review_points", "kind", "confidence", "title", "accounts",
                    "crm_writes", "decided_by", "decided_at", "comment"])
        for p in rows:
            t = p["triage"]
            accounts = sorted({str(c.get("account_name") or "") for c in p["changes"]})
            w.writerow([p["id"], p["status"], t.label, t.points, KINDS.get(p["kind"], p["kind"]), p["confidence"],
                        p["title"], "; ".join(accounts), t.writes, p.get("decided_by") or "",
                        p.get("decided_at") or "", p.get("decision_comment") or ""])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=bhsync-{tab}.csv"})

    @app.get("/matches")
    def matches():
        run = store.last_ok_run()
        rows = (run or {}).get("matches", [])
        by_slug: dict[str, list[dict]] = {}
        for p in store.list():
            if p.get("location_slug"):
                by_slug.setdefault(p["location_slug"], []).append(p)
        outcome_counts: dict[str, int] = {}
        for r in rows:
            outcome_counts[r["outcome"]] = outcome_counts.get(r["outcome"], 0) + 1
        order = {"needs_fix": 0, "new": 1, "ok": 2}
        rows = sorted(rows, key=lambda r: (order.get(r["outcome"], 3), r["location"]["name"]))
        return render_template("matches.html", run=run, rows=rows, by_slug=by_slug, outcome_counts=outcome_counts)

    @app.get("/activity")
    def activity():
        events = store.recent_events()
        event_counts: dict[str, int] = {}
        for e in events:
            event_counts[e["event"]] = event_counts.get(e["event"], 0) + 1
        return render_template("activity.html", events=events, event_counts=event_counts,
                               runs=store.recent_runs(10))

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
