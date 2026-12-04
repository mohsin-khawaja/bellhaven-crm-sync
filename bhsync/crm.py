"""Thin client for the CRM sandbox REST API."""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Fields we are allowed to send on create/update (server-managed fields are excluded).
WRITABLE_FIELDS = {
    "name", "parent_id", "billing_street", "billing_city", "billing_state", "billing_zip",
    "care_type", "status", "phone", "lifetime_revenue", "outstanding_ar",
    "chow_current_account", "duplicate_of_account", "note",
}
VALID_STATUSES = {"Active", "Inactive", "Needs Review"}


class CRMError(RuntimeError):
    pass


class CRMClient:
    def __init__(self, api_url: str, token: str, session: requests.Session | None = None,
                 timeout: float = 20.0):
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}"})
        if session is None:
            # Retry idempotent reads on transient errors. Writes are never auto-retried.
            retry = Retry(total=4, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504),
                          allowed_methods=frozenset({"GET"}))
            self.session.mount("https://", HTTPAdapter(max_retries=retry))
            self.session.mount("http://", HTTPAdapter(max_retries=retry))

    # -- low level -------------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs) -> dict:
        resp = self.session.request(method, f"{self.api_url}{path}", timeout=self.timeout, **kwargs)
        if resp.status_code >= 400:
            raise CRMError(f"{method} {path} -> HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    @staticmethod
    def _unwrap(payload: dict) -> dict:
        """Accept either a bare record or {"data": record}."""
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"]
        return payload

    # -- accounts --------------------------------------------------------------
    def list_accounts(self, **filters) -> list[dict]:
        out, page = [], 1
        while True:
            params = {**filters, "page": page, "page_size": 100}
            payload = self._request("GET", "/accounts", params=params)
            rows = payload.get("data", [])
            out.extend(rows)
            total = payload.get("total", len(out))
            if not rows or len(out) >= total:
                return out
            page += 1

    def get_account(self, account_id: str) -> dict:
        return self._unwrap(self._request("GET", f"/accounts/{account_id}"))

    def update_account(self, account_id: str, fields: dict) -> dict:
        self._check(fields)
        return self._unwrap(self._request("PATCH", f"/accounts/{account_id}", json=fields))

    def create_account(self, fields: dict) -> dict:
        self._check(fields)
        return self._unwrap(self._request("POST", "/accounts", json=fields))

    # -- contacts (read-only use: evidence) ------------------------------------
    def list_contacts(self, **filters) -> list[dict]:
        out, page = [], 1
        while True:
            payload = self._request("GET", "/contacts", params={**filters, "page": page, "page_size": 100})
            rows = payload.get("data", [])
            out.extend(rows)
            if not rows or len(out) >= payload.get("total", len(out)):
                return out
            page += 1

    @staticmethod
    def _check(fields: dict) -> None:
        bad = set(fields) - WRITABLE_FIELDS
        if bad:
            raise CRMError(f"refusing to write non-writable fields: {sorted(bad)}")
        if "status" in fields and fields["status"] not in VALID_STATUSES:
            raise CRMError(f"invalid status {fields['status']!r}")
