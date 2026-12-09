"""The proposal model: one reviewable, self-contained change to the CRM."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

# kind -> human label shown in the review app
KINDS = {
    "create": "New location: create account",
    "reparent": "Wrong parent: re-parent",
    "chow": "Wrong parent + open AR: CHOW to new account",
    "chow_link": "Ownership changed: link CHOW record",
    "rename": "Name update",
    "fix_fields": "Address / field correction",
    "duplicate": "Duplicate: mark inactive",
    "reactivate": "Reactivate account",
    "flag_not_on_site": "Not on website: flag for review",
}

NEW_ACCOUNT_REF = "$new"  # placeholder, resolved at apply time to the id of an account created earlier in the same proposal


@dataclass
class Proposal:
    kind: str
    title: str
    summary: str
    confidence: str  # high | medium | low
    actions: list[dict]
    changes: list[dict]  # display rows: {account_id, account_name, field, before, after}
    evidence: dict
    key_material: dict
    location_slug: str = ""
    account_ids: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Stable identity of *what* is being proposed. Re-runs that would propose the same
        change produce the same key, which is how already-decided items are suppressed."""
        blob = json.dumps(self.key_material, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["key"] = self.key
        return d


def update_action(account: dict, set_fields: dict, note: str = "") -> dict:
    """PATCH action with optimistic-concurrency expectations captured from the snapshot."""
    return {
        "op": "update",
        "account_id": account["account_id"],
        "set": set_fields,
        "expect": {k: account.get(k) for k in set_fields},
        "append_note": note,
    }


def create_action(fields: dict, note: str = "") -> dict:
    return {"op": "create", "fields": fields, "append_note": note}


def _display_before(account: dict, f: str):
    """The current value as a reviewer should read it: a parent id alone is meaningless, so show its name."""
    if f == "parent_id":
        pid = account.get("parent_id") or ""
        if not pid:
            return "(no parent)"
        return f"{pid} ({account['parent_name']})" if account.get("parent_name") else pid
    return account.get(f, "")


def change_rows(account: dict | None, set_fields: dict, name: str = "") -> list[dict]:
    """Display rows for the review card. Display only: the executor works from the actions."""
    rows = []
    for f, v in set_fields.items():
        rows.append({
            "account_id": account["account_id"] if account else NEW_ACCOUNT_REF,
            "account_name": account["name"] if account else name,
            "field": f,
            "before": _display_before(account, f) if account else "",
            "after": v,
        })
    return rows
