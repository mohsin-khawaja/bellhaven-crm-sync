"""Apply an approved proposal to the CRM. This is the ONLY code path that writes.

Safety properties:
- Preflight: every account we are about to PATCH is re-read, and the fields we change must
  still hold the values the reviewer saw. Otherwise the proposal is marked *stale* and
  nothing is written (re-run the pipeline to get a fresh proposal).
- Creates are guarded: if a live account already exists at that address under the target
  parent, we refuse (stale) instead of creating a second copy.
- Partial progress (an account created before a later step failed) is recorded on the
  proposal, so a retry reuses it rather than creating another.
- Post-write verification: touched accounts are re-read and checked.
"""
from __future__ import annotations

from .crm import CRMClient
from .matcher import is_retired
from .normalize import norm_zip, streets_match
from .proposals import NEW_ACCOUNT_REF
from .store import APPLIED, FAILED, PENDING, REJECTED, STALE, Store


class StaleProposal(Exception):
    pass


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return float(a or 0) == float(b or 0)
        except (TypeError, ValueError):
            return False
    return str(a or "").strip() == str(b or "").strip()


def _append_note(existing: str, line: str) -> str:
    if not line:
        return existing or ""
    return f"{existing}\n{line}" if existing else line


def _created_id(payload: dict) -> str:
    for k in ("account_id", "id"):
        if payload.get(k):
            return payload[k]
    return ""


def preflight(crm: CRMClient, proposal: dict) -> None:
    created_already = proposal.get("result", {}).get("created_id")
    for action in proposal["actions"]:
        if action["op"] == "update":
            current = crm.get_account(action["account_id"])
            drift = {f: {"expected": exp, "actual": current.get(f)}
                     for f, exp in action["expect"].items() if not _same(current.get(f), exp)}
            if drift:
                raise StaleProposal(f"account {action['account_id']} changed since this was proposed: {drift}")
        elif action["op"] == "create" and not created_already:
            f = action["fields"]
            for acct in crm.list_accounts(state=f["billing_state"]):
                if (acct.get("parent_id") == f.get("parent_id") and not is_retired(acct)
                        and streets_match(acct["billing_street"], f["billing_street"])
                        and norm_zip(acct["billing_zip"]) == norm_zip(f["billing_zip"])):
                    raise StaleProposal(
                        f"an account already exists at {f['billing_street']} under this parent: "
                        f"{acct['account_id']} ({acct['name']})")


def execute(crm: CRMClient, proposal: dict, result: dict) -> dict:
    """Run the actions in order, recording progress in `result` as we go (so a failure
    halfway still tells us which account was already created)."""
    result.setdefault("created_id", "")
    result.setdefault("writes", [])
    for action in proposal["actions"]:
        note = action.get("append_note", "")
        if action["op"] == "create":
            if result["created_id"]:
                result["writes"].append({"op": "create", "reused": result["created_id"]})
                continue
            fields = dict(action["fields"])
            if note:
                fields["note"] = _append_note(fields.get("note", ""), note)
            created = crm.create_account(fields)
            new_id = _created_id(created)
            if not new_id:
                raise RuntimeError(f"create returned no account id: {created!r}")
            result["created_id"] = new_id
            result["writes"].append({"op": "create", "account_id": new_id, "fields": fields})
        elif action["op"] == "update":
            fields = {k: (result["created_id"] if v == NEW_ACCOUNT_REF else v) for k, v in action["set"].items()}
            if NEW_ACCOUNT_REF in action["set"].values() and not result["created_id"]:
                raise RuntimeError("update references a new account, but none was created")
            if note:
                current = crm.get_account(action["account_id"])
                fields["note"] = _append_note(current.get("note", ""), note)
            crm.update_account(action["account_id"], fields)
            result["writes"].append({"op": "update", "account_id": action["account_id"], "fields": fields})
    return result


def verify(crm: CRMClient, result: dict) -> list[str]:
    problems = []
    for w in result["writes"]:
        acct_id = w.get("account_id") or w.get("reused")
        if not acct_id or "fields" not in w:
            continue
        current = crm.get_account(acct_id)
        for f, v in w["fields"].items():
            if not _same(current.get(f), v):
                problems.append(f"{acct_id}.{f}: expected {v!r}, CRM has {current.get(f)!r}")
    return problems


def apply_proposal(crm: CRMClient, store: Store, proposal_id: int, reviewer: str = "", comment: str = "") -> dict:
    """Approve + apply. Returns {"status": ..., "message": ..., ...} for the UI."""
    proposal = store.get(proposal_id)
    if proposal is None:
        return {"status": "error", "message": "no such proposal"}
    if proposal["status"] not in (PENDING, FAILED):  # failed = approved but did not land; retry allowed
        return {"status": "error", "message": f"proposal is {proposal['status']}; only pending/failed can be applied"}
    try:
        preflight(crm, proposal)
    except StaleProposal as exc:
        store.set_status(proposal_id, STALE, reviewer=reviewer, comment=comment, result={"error": str(exc)})
        return {"status": STALE, "message": f"Not applied: {exc}. Re-run the pipeline for a fresh proposal."}

    result: dict = {"created_id": proposal.get("result", {}).get("created_id", ""), "writes": []}
    try:
        execute(crm, proposal, result)
        problems = verify(crm, result)
        if problems:
            result["verify_problems"] = problems
            store.set_status(proposal_id, FAILED, reviewer=reviewer, comment=comment, result=result, decided=True)
            return {"status": FAILED, "message": "Written, but verification failed: " + "; ".join(problems)}
    except Exception as exc:  # noqa: BLE001 - surface any API failure to the reviewer
        result["error"] = str(exc)
        store.set_status(proposal_id, FAILED, reviewer=reviewer, comment=comment, result=result, decided=True)
        return {"status": FAILED, "message": f"Failed: {exc}"}

    store.set_status(proposal_id, APPLIED, reviewer=reviewer, comment=comment, result=result, decided=True)
    created = f" Created account {result['created_id']}." if result.get("created_id") else ""
    return {"status": APPLIED, "message": f"Applied {len(result['writes'])} write(s).{created}", "result": result}


def reject_proposal(store: Store, proposal_id: int, reviewer: str = "", comment: str = "") -> dict:
    proposal = store.get(proposal_id)
    if proposal is None or proposal["status"] not in (PENDING, FAILED):
        return {"status": "error", "message": "only pending/failed proposals can be rejected"}
    store.set_status(proposal_id, REJECTED, reviewer=reviewer, comment=comment, decided=True)
    return {"status": REJECTED, "message": "Rejected. It will not be proposed again."}
