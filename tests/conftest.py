"""Shared fixtures: an in-memory fake of the CRM API and a fake website fetcher,
both seeded from snapshots of the real sandbox (tests/fixtures)."""
from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

from bhsync.config import Config
from bhsync.crm import CRMClient, CRMError
from bhsync.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
SITE = "https://bellhaven.test"


def load(name):
    return json.loads((FIXTURES / name).read_text())


class FakeCRM(CRMClient):
    """Mimics the sandbox API semantics we rely on (no network)."""

    def __init__(self, accounts, contacts):
        self.accounts = {a["account_id"]: copy.deepcopy(a) for a in accounts}
        self.contacts = copy.deepcopy(contacts)
        self.writes: list[tuple] = []
        self._ids = itertools.count(1)

    def _parent_name(self, pid):
        return self.accounts[pid]["name"] if pid in self.accounts else ""

    def list_accounts(self, **filters):
        rows = list(self.accounts.values())
        if filters.get("state"):
            rows = [a for a in rows if a["billing_state"] == filters["state"]]
        return copy.deepcopy(rows)

    def get_account(self, account_id):
        if account_id not in self.accounts:
            raise CRMError("Account not found")
        return copy.deepcopy(self.accounts[account_id])

    def update_account(self, account_id, fields):
        self._check(fields)
        acct = self.accounts[account_id]
        acct.update(fields)
        acct["parent_name"] = self._parent_name(acct.get("parent_id", ""))
        acct["updated_at"] = "now"
        self.writes.append(("PATCH", account_id, dict(fields)))
        return copy.deepcopy(acct)

    def create_account(self, fields):
        self._check(fields)
        new_id = f"001TEST{next(self._ids):011d}"
        acct = {k: "" for k in ("name", "parent_id", "billing_street", "billing_city", "billing_state",
                                "billing_zip", "care_type", "phone", "chow_current_account",
                                "duplicate_of_account", "note")}
        acct.update({"status": "Active", "lifetime_revenue": 0, "outstanding_ar": 0})
        acct.update(fields)
        acct.update({"account_id": new_id, "parent_name": self._parent_name(fields.get("parent_id", "")),
                     "created_by_candidate": True, "updated_at": "now"})
        self.accounts[new_id] = acct
        self.writes.append(("POST", new_id, dict(fields)))
        return copy.deepcopy(acct)

    def list_contacts(self, **filters):
        return copy.deepcopy(self.contacts)


def site_fetcher(pages=None):
    pages = pages if pages is not None else load("site_pages.json")

    def fetch(url):
        u = urlparse(url)
        key = u.path + (f"?{u.query}" if u.query else "")
        if key not in pages:
            raise RuntimeError(f"404 {key}")
        return pages[key]

    return fetch


@pytest.fixture
def crm():
    return FakeCRM(load("crm_accounts.json"), load("crm_contacts.json"))


@pytest.fixture
def fetch():
    return site_fetcher()


@pytest.fixture
def cfg(tmp_path):
    return Config(site_url=SITE, api_url=f"{SITE}/api/v1", api_token="test-token",
                  db_path=str(tmp_path / "test.db"), parent_account_name="Bellhaven Senior Living (Parent Account)",
                  parent_account_id="", min_scrape_ratio=0.8)


@pytest.fixture
def store(cfg):
    return Store(cfg.db_path)
