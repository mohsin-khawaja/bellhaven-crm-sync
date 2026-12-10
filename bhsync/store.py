"""SQLite persistence: runs, proposals (the review queue + decision ledger), and an audit log."""
from __future__ import annotations

import functools
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .proposals import Proposal

# Proposal lifecycle
PENDING, APPLIED, REJECTED, FAILED, STALE, OBSOLETE = (
    "pending", "applied", "rejected", "failed", "stale", "obsolete")
DECIDED = {APPLIED, REJECTED}  # never re-proposed

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,            -- running | ok | failed
    stats_json TEXT,
    matches_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,        -- idempotency key (see Proposal.key)
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    confidence TEXT NOT NULL,
    location_slug TEXT,
    account_ids_json TEXT NOT NULL,
    actions_json TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    status TEXT NOT NULL,
    first_seen_run INTEGER,
    last_seen_run INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    decision_comment TEXT,
    result_json TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id INTEGER,
    run_id INTEGER,
    at TEXT NOT NULL,
    event TEXT NOT NULL,
    detail_json TEXT
);
"""


def _locked(method):
    """Serialize access to the shared connection. The review app serves requests on several threads
    (the CRM checks run in parallel), and one sqlite3 connection must not be used by two at once."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    # --- runs -------------------------------------------------------------
    @_locked
    def start_run(self) -> int:
        with self.tx() as c:
            return c.execute("INSERT INTO runs (started_at, status) VALUES (?, 'running')", (now(),)).lastrowid

    @_locked
    def finish_run(self, run_id: int, status: str, stats: dict | None = None,
                   matches: list | None = None, error: str = "") -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET finished_at=?, status=?, stats_json=?, matches_json=?, error=? WHERE id=?",
                      (now(), status, json.dumps(stats or {}), json.dumps(matches or []), error, run_id))

    @_locked
    def last_ok_run(self) -> dict | None:
        row = self.conn.execute("SELECT * FROM runs WHERE status='ok' ORDER BY id DESC LIMIT 1").fetchone()
        return self._run(row)

    @_locked
    def last_run(self) -> dict | None:
        return self._run(self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone())

    @_locked
    def recent_runs(self, limit: int = 10) -> list[dict]:
        return [self._run(r) for r in self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]

    @staticmethod
    def _run(row) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        d["stats"] = json.loads(d.pop("stats_json") or "{}")
        d["matches"] = json.loads(d.pop("matches_json") or "[]")
        return d

    # --- proposals -----------------------------------------------------------
    @_locked
    def upsert_generated(self, run_id: int, generated: list[Proposal]) -> dict:
        """Merge this run's proposals into the queue. Returns counts.

        - new key                       -> inserted as pending
        - key already applied/rejected  -> suppressed (already decided; never re-proposed)
        - key pending/stale/failed/obsolete -> refreshed with the latest snapshot, back to pending
        - pending proposals not generated this run -> obsolete (the CRM or site changed underneath)
        """
        counts = {"new": 0, "refreshed": 0, "suppressed_decided": 0, "obsoleted": 0}
        seen: set[str] = set()
        ts = now()
        with self.tx() as c:
            for p in generated:
                if p.key in seen:
                    continue
                seen.add(p.key)
                row = c.execute("SELECT id, status FROM proposals WHERE key=?", (p.key,)).fetchone()
                payload = (p.kind, p.title, p.summary, p.confidence, p.location_slug,
                           json.dumps(p.account_ids), json.dumps(p.actions), json.dumps(p.changes),
                           json.dumps(p.evidence))
                if row is None:
                    pid = c.execute(
                        """INSERT INTO proposals (kind, title, summary, confidence, location_slug,
                           account_ids_json, actions_json, changes_json, evidence_json, key, status,
                           first_seen_run, last_seen_run, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        payload + (p.key, PENDING, run_id, run_id, ts, ts)).lastrowid
                    self._event(c, pid, run_id, "proposed", {"kind": p.kind})
                    counts["new"] += 1
                elif row["status"] in DECIDED:
                    c.execute("UPDATE proposals SET last_seen_run=? WHERE id=?", (run_id, row["id"]))
                    counts["suppressed_decided"] += 1
                else:
                    c.execute(
                        """UPDATE proposals SET kind=?, title=?, summary=?, confidence=?, location_slug=?,
                           account_ids_json=?, actions_json=?, changes_json=?, evidence_json=?,
                           status=?, last_seen_run=?, updated_at=? WHERE id=?""",
                        payload + (PENDING, run_id, ts, row["id"]))
                    if row["status"] != PENDING:
                        self._event(c, row["id"], run_id, "reopened", {"from": row["status"]})
                    counts["refreshed"] += 1
            stale = c.execute("SELECT id, key FROM proposals WHERE status=?", (PENDING,)).fetchall()
            for row in stale:
                if row["key"] not in seen:
                    c.execute("UPDATE proposals SET status=?, updated_at=? WHERE id=?", (OBSOLETE, ts, row["id"]))
                    self._event(c, row["id"], run_id, "obsoleted", {})
                    counts["obsoleted"] += 1
        return counts

    @_locked
    def import_decided(self, records: list[dict], *, decided_at: str, decided_by: str, source: str) -> dict:
        """Load decisions made outside this ledger (e.g. a run recorded in docs/RUN_LOG.md) so a fresh
        clone shows them and never re-proposes them. Keys already in the ledger are left untouched."""
        counts = {"imported": 0, "already_present": 0}
        ts = now()
        with self.tx() as c:
            for r in records:
                if r["status"] not in DECIDED:
                    raise ValueError(f"only decided proposals can be imported, got {r['status']!r}: {r['title']}")
                if c.execute("SELECT 1 FROM proposals WHERE key=?", (r["key"],)).fetchone():
                    counts["already_present"] += 1
                    continue
                created = r.get("created_id", "")
                comment = f"Imported from {source}" + (f"; created account {created}" if created else "")
                pid = c.execute(
                    """INSERT INTO proposals (kind, title, summary, confidence, location_slug,
                       account_ids_json, actions_json, changes_json, evidence_json, key, status,
                       created_at, updated_at, decided_at, decided_by, decision_comment, result_json)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (r["kind"], r["title"], r["summary"], r["confidence"], r.get("location_slug", ""),
                     json.dumps(r["account_ids"]), json.dumps(r["actions"]), json.dumps(r["changes"]),
                     json.dumps(r["evidence"]), r["key"], r["status"], ts, ts, decided_at, decided_by, comment,
                     json.dumps({"created_id": created, "imported_from": source}))).lastrowid
                self._event(c, pid, None, "imported", {"status": r["status"], "decided_at": decided_at,
                                                       "source": source})
                counts["imported"] += 1
        return counts

    @_locked
    def get(self, proposal_id: int) -> dict | None:
        return self._proposal(self.conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone())

    @_locked
    def list(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self.conn.execute("SELECT * FROM proposals WHERE status=? ORDER BY id", (status,))
        else:
            rows = self.conn.execute("SELECT * FROM proposals ORDER BY id")
        return [self._proposal(r) for r in rows]

    @_locked
    def counts(self) -> dict:
        return {r["status"]: r["n"] for r in self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM proposals GROUP BY status")}

    @_locked
    def set_status(self, proposal_id: int, status: str, *, reviewer: str = "", comment: str = "",
                   result: dict | None = None, decided: bool = False) -> None:
        ts = now()
        with self.tx() as c:
            if decided:
                c.execute("""UPDATE proposals SET status=?, updated_at=?, decided_at=?, decided_by=?,
                             decision_comment=?, result_json=? WHERE id=?""",
                          (status, ts, ts, reviewer, comment, json.dumps(result or {}), proposal_id))
            else:
                c.execute("UPDATE proposals SET status=?, updated_at=?, result_json=? WHERE id=?",
                          (status, ts, json.dumps(result or {}), proposal_id))
            self._event(c, proposal_id, None, status, {"reviewer": reviewer, "comment": comment, **(result or {})})

    @_locked
    def reopen(self, proposal_id: int, reviewer: str = "") -> bool:
        """Human override: move a rejected proposal back to pending (the pipeline never does this)."""
        with self.tx() as c:
            n = c.execute("""UPDATE proposals SET status=?, updated_at=?, decided_at=NULL, decided_by=NULL,
                             decision_comment=NULL WHERE id=? AND status=?""",
                          (PENDING, now(), proposal_id, REJECTED)).rowcount
            if n:
                self._event(c, proposal_id, None, "reopened", {"reviewer": reviewer})
        return bool(n)

    @_locked
    def events(self, proposal_id: int) -> list[dict]:
        return [dict(r, detail=json.loads(r["detail_json"] or "{}")) for r in self.conn.execute(
            "SELECT * FROM events WHERE proposal_id=? ORDER BY id", (proposal_id,))]

    @_locked
    def recent_events(self, limit: int = 300) -> list[dict]:
        """The audit log across every proposal, newest first, with each proposal's title and kind."""
        rows = self.conn.execute(
            """SELECT e.*, p.title AS title, p.kind AS kind, p.status AS proposal_status
               FROM events e LEFT JOIN proposals p ON p.id = e.proposal_id
               ORDER BY e.id DESC LIMIT ?""", (limit,))
        return [dict(r, detail=json.loads(r["detail_json"] or "{}")) for r in rows]

    @staticmethod
    def _event(c, proposal_id, run_id, event, detail) -> None:
        c.execute("INSERT INTO events (proposal_id, run_id, at, event, detail_json) VALUES (?,?,?,?,?)",
                  (proposal_id, run_id, now(), event, json.dumps(detail)))

    @staticmethod
    def _proposal(row) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        for k in ("account_ids", "actions", "changes", "evidence", "result"):
            raw = d.pop(f"{k}_json")
            d[k] = json.loads(raw) if raw else ({} if k == "result" else [])
        return d
