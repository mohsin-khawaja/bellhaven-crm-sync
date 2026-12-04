"""Match website locations to CRM accounts and turn the differences into proposals.

Approach (see README for the reasoning):

1. Identity = physical address. A CRM account is the same facility as a website location
   when the normalized street matches and the zip or city agrees. Names are NOT used to
   decide identity because ownership changes rename facilities; they are used to explain.
2. Fallback for records with no usable street (PO Box / blank): same city + state and a
   near-identical name.
3. Several accounts at one location = a duplicate cluster. One survivor is picked by a
   fixed, explainable ranking; the rest are proposed as duplicates of it.
4. The survivor is then diffed against the website: parent (with the CHOW billing SOP),
   name, address fields, status.
5. Accounts under the Bellhaven parent that match no website location are checked for a
   new owner at the same address (ownership change) or else flagged for human review.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .normalize import (
    has_physical_street, name_key, name_similarity, norm_city, norm_phone, norm_street,
    norm_zip, streets_match,
)
from .proposals import (
    NEW_ACCOUNT_REF, Proposal, change_rows, create_action, update_action,
)
from .scraper import Location

NAME_FALLBACK_MIN = 90  # name similarity needed when the CRM street is a PO box / blank
NEAR_MISS_NAME_MIN = 60

SNAPSHOT_FIELDS = (
    "account_id", "name", "parent_id", "parent_name", "billing_street", "billing_city",
    "billing_state", "billing_zip", "care_type", "status", "phone", "lifetime_revenue",
    "outstanding_ar", "chow_current_account", "duplicate_of_account", "note",
)


# --- small predicates --------------------------------------------------------------

def is_billing_protected(acct: dict) -> bool:
    """SOP: revenue history AND outstanding AR > 0 -> billing needs the old account preserved."""
    return float(acct.get("lifetime_revenue") or 0) > 0 and float(acct.get("outstanding_ar") or 0) > 0


def has_billing_history(acct: dict) -> bool:
    return float(acct.get("lifetime_revenue") or 0) > 0 or float(acct.get("outstanding_ar") or 0) > 0


def is_retired(acct: dict) -> bool:
    """Already resolved by an earlier decision: a duplicate, or an old CHOW record."""
    return bool(acct.get("duplicate_of_account") or acct.get("chow_current_account"))


def snapshot(acct: dict, role: str = "") -> dict:
    s = {k: acct.get(k, "") for k in SNAPSHOT_FIELDS}
    if role:
        s["role"] = role
    return s


def sop_check(acct: dict) -> dict:
    protected = is_billing_protected(acct)
    return {
        "lifetime_revenue": acct.get("lifetime_revenue") or 0,
        "outstanding_ar": acct.get("outstanding_ar") or 0,
        "protected": protected,
        "decision": (
            "Revenue history AND outstanding AR > 0: keep old account untouched, create a new "
            "account under the correct parent, and point chow_current_account at it."
            if protected else
            "No revenue history or no outstanding AR: re-parent the existing account directly."
        ),
    }


# --- matching ------------------------------------------------------------------------

@dataclass
class Candidate:
    account: dict
    method: str  # "address" | "name_fallback"
    name_sim: float
    signals: list[dict]


@dataclass
class LocationMatch:
    location: Location
    candidates: list[Candidate] = field(default_factory=list)
    near_misses: list[dict] = field(default_factory=list)
    survivor: dict | None = None
    outcome: str = ""  # ok | needs_fix | new


def _signals(loc: Location, acct: dict, contacts_by_acct: dict[str, list[dict]]) -> list[dict]:
    admin_names = {c["name"].strip().lower() for c in contacts_by_acct.get(acct["account_id"], [])}
    sim = name_similarity(loc.name, acct["name"])
    return [
        {"label": "Street address", "ok": streets_match(loc.street, acct["billing_street"]),
         "detail": f"site '{loc.street}' vs CRM '{acct['billing_street']}'"},
        {"label": "City / state", "ok": norm_city(loc.city) == norm_city(acct["billing_city"]) and loc.state == acct["billing_state"],
         "detail": f"{loc.city}, {loc.state} vs {acct['billing_city']}, {acct['billing_state']}"},
        {"label": "Zip", "ok": norm_zip(loc.zip) == norm_zip(acct["billing_zip"]),
         "detail": f"{loc.zip} vs {acct['billing_zip']}"},
        {"label": "Name", "ok": name_key(loc.name) == name_key(acct["name"]),
         "detail": f"similarity {sim:.0f}/100: '{loc.name}' vs '{acct['name']}'"},
        {"label": "Phone", "ok": bool(loc.phone) and norm_phone(loc.phone) == norm_phone(acct["phone"]),
         "detail": f"{loc.phone} vs {acct['phone']}"},
        {"label": "Care type", "ok": (acct["care_type"] in loc.care_types) if loc.care_types else None,
         "detail": f"site {loc.care_types} vs CRM '{acct['care_type']}'"},
        {"label": "Administrator is a CRM contact", "ok": bool(loc.administrator) and loc.administrator.lower() in admin_names,
         "detail": loc.administrator or "n/a"},
    ]


def match_location(loc: Location, facilities: list[dict], contacts_by_acct) -> LocationMatch:
    lm = LocationMatch(location=loc)
    for acct in facilities:
        sim = name_similarity(loc.name, acct["name"])
        same_state = acct["billing_state"] == loc.state
        same_city = same_state and norm_city(acct["billing_city"]) == norm_city(loc.city)
        same_zip = norm_zip(acct["billing_zip"]) == norm_zip(loc.zip)
        method = ""
        if same_state and streets_match(loc.street, acct["billing_street"]) and (same_zip or same_city):
            method = "address"
        elif same_city and not has_physical_street(acct["billing_street"]) and sim >= NAME_FALLBACK_MIN:
            method = "name_fallback"

        if method:
            lm.candidates.append(Candidate(acct, method, sim, _signals(loc, acct, contacts_by_acct)))
        elif (same_city or same_zip) and (sim >= NEAR_MISS_NAME_MIN) or sim >= NAME_FALLBACK_MIN:
            reason = []
            if not same_state:
                reason.append(f"different state ({acct['billing_city']}, {acct['billing_state']})")
            elif has_physical_street(acct["billing_street"]):
                reason.append(f"different street ('{acct['billing_street']}' vs '{loc.street}')")
            if not same_city and same_state:
                reason.append(f"different city ({acct['billing_city']})")
            lm.near_misses.append({
                "account": snapshot(acct), "name_similarity": round(sim),
                "why_rejected": "; ".join(reason) or "insufficient evidence",
            })
    lm.near_misses = sorted(lm.near_misses, key=lambda n: -n["name_similarity"])[:3]
    return lm


def survivor_rank(acct: dict, loc: Location | None, parent_id: str, contacts_by_acct) -> tuple:
    """Higher sorts first. Each component is explainable to a reviewer."""
    admin = (loc.administrator.lower() if loc and loc.administrator else "")
    contact_names = {c["name"].strip().lower() for c in contacts_by_acct.get(acct["account_id"], [])}
    return (
        acct.get("parent_id") == parent_id,                                   # already under the right parent
        has_billing_history(acct),                                            # keeps billing history on the survivor
        acct.get("status") == "Active",
        bool(loc and loc.phone and norm_phone(loc.phone) == norm_phone(acct["phone"])),
        bool(admin and admin in contact_names),                               # site administrator is a contact here
        bool(loc and acct["billing_street"].strip().lower() == loc.street.strip().lower()),
        name_similarity(loc.name, acct["name"]) if loc else 0,
    )


SURVIVOR_RULES = [
    "already under the correct parent", "has billing history", "status Active",
    "phone matches website", "website administrator is a contact on it",
    "street written exactly as on the website", "closest name", "lowest account id (tie-break)",
]


def pick_survivor(accts: list[dict], loc: Location | None, parent_id: str, contacts_by_acct) -> dict:
    ordered = sorted(accts, key=lambda a: a["account_id"])  # deterministic tie-break
    return max(ordered, key=lambda a: survivor_rank(a, loc, parent_id, contacts_by_acct))


# --- proposal generation -------------------------------------------------------------

class ProposalBuilder:
    def __init__(self, locations: list[Location], accounts: list[dict], contacts: list[dict],
                 parent_id: str, today: date | None = None):
        self.locations = locations
        self.accounts = accounts
        self.by_id = {a["account_id"]: a for a in accounts}
        self.parent_id = parent_id
        self.parent_name = self.by_id.get(parent_id, {}).get("name", "Bellhaven parent")
        self.today = (today or date.today()).isoformat()
        self.contacts_by_acct: dict[str, list[dict]] = {}
        for c in contacts:
            if c.get("is_active", True):
                self.contacts_by_acct.setdefault(c["account_id"], []).append(c)
        parent_ids = {a["parent_id"] for a in accounts if a.get("parent_id")}
        self.facilities = [
            a for a in accounts
            if a["account_id"] not in parent_ids and not a["name"].endswith("(Parent Account)")
        ]
        self.proposals: list[Proposal] = []
        self.matches: list[LocationMatch] = []

    # ------------------------------------------------------------------
    def build(self) -> "BuildResult":
        live = [a for a in self.facilities if not is_retired(a)]
        matched_ids: set[str] = set()

        # 1) each website location -> candidate accounts
        for loc in self.locations:
            lm = match_location(loc, live, self.contacts_by_acct)
            self.matches.append(lm)
        self._resolve_conflicts()

        # 2) diff each cluster against the website
        for lm in self.matches:
            matched_ids.update(c.account["account_id"] for c in lm.candidates)
            if not lm.candidates:
                lm.outcome = "new"
                self._propose_create(lm)
            else:
                before = len(self.proposals)
                self._propose_for_cluster(lm)
                lm.outcome = "needs_fix" if len(self.proposals) > before else "ok"

        # 3) Bellhaven accounts the website no longer lists
        for acct in live:
            if acct.get("parent_id") == self.parent_id and acct["account_id"] not in matched_ids:
                self._propose_for_unlisted(acct, live)

        return BuildResult(self.proposals, self.matches, self.parent_id)

    def _resolve_conflicts(self) -> None:
        """An account may only belong to one location: keep it on its strongest match."""
        best: dict[str, tuple] = {}
        for i, lm in enumerate(self.matches):
            for c in lm.candidates:
                score = (c.method == "address", c.name_sim)
                aid = c.account["account_id"]
                if aid not in best or score > best[aid][0]:
                    best[aid] = (score, i)
        for i, lm in enumerate(self.matches):
            lm.candidates = [c for c in lm.candidates if best[c.account["account_id"]][1] == i]

    # ------------------------------------------------------------------
    def _note(self, text: str) -> str:
        return f"[bhsync {self.today}] {text}"

    def _base_evidence(self, lm: LocationMatch | None, accounts: list[tuple[dict, str]]) -> dict:
        ev = {
            "location": lm.location.to_dict() if lm else None,
            "accounts": [snapshot(a, role) for a, role in accounts],
            "signals": [],
            "near_misses": lm.near_misses if lm else [],
            "notes": [],
        }
        if lm and not lm.location.in_directory:
            ev["notes"].append(
                "This community is not in the paginated website directory; it was found via a link on: "
                + ", ".join(lm.location.found_on))
        return ev

    def _add(self, p: Proposal) -> None:
        self.proposals.append(p)

    # ------------------------------------------------------------------
    def _propose_create(self, lm: LocationMatch) -> None:
        loc = lm.location
        fields = self._fields_from_location(loc)
        note = self._note(f"Created from Bellhaven website listing {loc.url}")
        ev = self._base_evidence(lm, [])
        ev["notes"].append("No CRM account shares this street address (any parent), and no "
                           "PO-box/blank-address account in the same city has a near-identical name.")
        if lm.near_misses:
            ev["notes"].append("Closest CRM records were considered and rejected; see 'Rejected candidates'.")
        self._add(Proposal(
            kind="create",
            title=f"Create '{loc.name}' under {self.parent_name}",
            summary=f"{loc.name} ({loc.street}, {loc.city}, {loc.state}) is on the website but has no CRM account.",
            confidence="medium" if lm.near_misses else "high",
            actions=[create_action(fields, note)],
            changes=change_rows(None, self._display(fields), loc.name),
            evidence=ev,
            key_material={"kind": "create", "slug": loc.slug, "street": norm_street(loc.street), "zip": loc.zip},
            location_slug=loc.slug,
        ))

    def _display(self, fields: dict) -> dict:
        """Same fields, but with the parent id annotated with its name for the reviewer."""
        return {k: (f"{v} ({self.parent_name})" if k == "parent_id" else v) for k, v in fields.items()}

    def _fields_from_location(self, loc: Location) -> dict:
        return {
            "name": loc.name,
            "parent_id": self.parent_id,
            "billing_street": loc.street,
            "billing_city": loc.city,
            "billing_state": loc.state,
            "billing_zip": loc.zip,
            "care_type": loc.care_types[0] if loc.care_types else "",
            "phone": loc.phone,
            "status": "Active",
        }

    # ------------------------------------------------------------------
    def _propose_for_cluster(self, lm: LocationMatch) -> None:
        loc = lm.location
        accts = [c.account for c in lm.candidates]
        survivor = pick_survivor(accts, loc, self.parent_id, self.contacts_by_acct)
        lm.survivor = survivor
        cand = next(c for c in lm.candidates if c.account is survivor)
        losers = [a for a in accts if a is not survivor]
        confidence = "high" if cand.method == "address" else "medium"

        def evidence(extra_accounts: list[tuple[dict, str]] = ()) -> dict:
            ev = self._base_evidence(lm, [(survivor, "matched account")] + list(extra_accounts))
            ev["signals"] = cand.signals
            ev["match_method"] = (
                "Street address + zip/city" if cand.method == "address"
                else "CRM street is a PO box/blank: matched on city + near-identical name")
            return ev

        # --- duplicates ---------------------------------------------------------
        for loser in losers:
            if is_billing_protected(loser) and loser.get("parent_id") != self.parent_id:
                # An old-owner record with open AR must be preserved (SOP), so link it, don't retire it.
                ev = self._base_evidence(lm, [(loser, "old-owner account (billing hold)"), (survivor, "current account")])
                ev["signals"] = _signals(loc, loser, self.contacts_by_acct)
                ev["sop"] = sop_check(loser)
                self._propose_chow_link(loser, survivor, ev, loc_slug=loc.slug)
            else:
                self._propose_duplicate(loser, survivor, lm, reason_loc=loc)

        # --- parent ---------------------------------------------------------------
        chow = False
        if survivor.get("parent_id") != self.parent_id:
            old_parent = survivor.get("parent_name") or "(no parent)"
            ev = evidence()
            ev["sop"] = sop_check(survivor)
            if is_billing_protected(survivor):
                chow = True
                fields = self._fields_from_location(loc)
                ev["notes"].append(
                    f"Old account stays exactly as-is under {old_parent} for billing; only "
                    "chow_current_account is set on it.")
                self._add(Proposal(
                    kind="chow",
                    title=f"CHOW: '{survivor['name']}' moves from {old_parent} to {self.parent_name}",
                    summary=(f"Website lists this facility under Bellhaven but CRM has it under {old_parent}. "
                             f"It has ${survivor['lifetime_revenue']:,} revenue and ${survivor['outstanding_ar']:,} "
                             "open AR, so per SOP a new account is created instead of re-parenting."),
                    confidence=confidence,
                    actions=[
                        create_action(fields, self._note(
                            f"CHOW successor of {survivor['account_id']} ({survivor['name']}, "
                            f"previously under {old_parent}); source {loc.url}")),
                        update_action(survivor, {"chow_current_account": NEW_ACCOUNT_REF}),
                    ],
                    changes=change_rows(None, self._display(fields), loc.name)
                    + change_rows(survivor, {"chow_current_account": "(new account id)"}),
                    evidence=ev,
                    key_material={"kind": "chow", "account": survivor["account_id"], "parent": self.parent_id},
                    location_slug=loc.slug, account_ids=[survivor["account_id"]],
                ))
            else:
                set_fields = {"parent_id": self.parent_id}
                self._add(Proposal(
                    kind="reparent",
                    title=f"Re-parent '{survivor['name']}': {old_parent} -> {self.parent_name}",
                    summary=(f"Website lists this facility as a Bellhaven community; CRM parent is {old_parent}. "
                             "No billing hold (SOP), so the existing account is re-parented."),
                    confidence=confidence,
                    actions=[update_action(survivor, set_fields, self._note(
                        f"Re-parented from {old_parent} to {self.parent_name}: listed on Bellhaven website {loc.url}"))],
                    changes=change_rows(survivor, {"parent_id": f"{self.parent_id} ({self.parent_name})"}),
                    evidence=ev,
                    key_material={"kind": "reparent", "account": survivor["account_id"], **set_fields},
                    location_slug=loc.slug, account_ids=[survivor["account_id"]],
                ))

        if chow:
            return  # the old account must be left exactly as it is

        # --- name -----------------------------------------------------------------
        if survivor["name"].strip().lower() != loc.name.strip().lower():
            cosmetic = name_key(survivor["name"]) == name_key(loc.name)
            ev = evidence()
            ev["notes"].append(
                "Names differ only in spelling/abbreviation; aligning to the official website name."
                if cosmetic else
                "Name in CRM looks outdated (likely pre-acquisition/rebrand); identity is established by address.")
            set_fields = {"name": loc.name}
            self._add(Proposal(
                kind="rename",
                title=f"Rename '{survivor['name']}' -> '{loc.name}'" + (" (cosmetic)" if cosmetic else ""),
                summary=("Standardize to the website spelling." if cosmetic
                         else "CRM name is outdated; the website lists this address under a new name."),
                confidence=confidence if not cosmetic else "high",
                actions=[update_action(survivor, set_fields, self._note(
                    f"Renamed from '{survivor['name']}' to match Bellhaven website {loc.url}"))],
                changes=change_rows(survivor, set_fields),
                evidence=ev,
                key_material={"kind": "rename", "account": survivor["account_id"], **set_fields},
                location_slug=loc.slug, account_ids=[survivor["account_id"]],
            ))

        # --- address / care type ------------------------------------------------------
        fix: dict = {}
        if not streets_match(loc.street, survivor["billing_street"]):
            fix["billing_street"] = loc.street
        if norm_city(loc.city) != norm_city(survivor["billing_city"]):
            fix["billing_city"] = loc.city
        if loc.state != survivor["billing_state"]:
            fix["billing_state"] = loc.state
        if norm_zip(loc.zip) != norm_zip(survivor["billing_zip"]):
            fix["billing_zip"] = loc.zip
        if loc.care_types and survivor["care_type"] not in loc.care_types:
            fix["care_type"] = loc.care_types[0]
        if fix:
            ev = evidence()
            if "billing_street" in fix and not has_physical_street(survivor["billing_street"]):
                ev["notes"].append("CRM street is a PO Box / blank; replacing with the physical address from the website.")
            self._add(Proposal(
                kind="fix_fields",
                title=f"Correct {', '.join(fix)} on '{survivor['name']}'",
                summary="CRM record disagrees with the website on: " + ", ".join(
                    f"{k} ('{survivor.get(k, '')}' -> '{v}')" for k, v in fix.items()),
                confidence="medium",
                actions=[update_action(survivor, fix, self._note(
                    "Corrected " + ", ".join(f"{k} (was '{survivor.get(k, '')}')" for k in fix)
                    + f" per Bellhaven website {loc.url}"))],
                changes=change_rows(survivor, fix),
                evidence=ev,
                key_material={"kind": "fix_fields", "account": survivor["account_id"], **fix},
                location_slug=loc.slug, account_ids=[survivor["account_id"]],
            ))

        # --- status -----------------------------------------------------------------
        if survivor.get("status") != "Active":
            set_fields = {"status": "Active"}
            self._add(Proposal(
                kind="reactivate",
                title=f"Reactivate '{survivor['name']}' (currently {survivor['status']})",
                summary="Facility is listed on the Bellhaven website, but the CRM account is not Active.",
                confidence=confidence,
                actions=[update_action(survivor, set_fields, self._note(
                    f"Reactivated: listed on Bellhaven website {loc.url}"))],
                changes=change_rows(survivor, set_fields),
                evidence=evidence(),
                key_material={"kind": "reactivate", "account": survivor["account_id"], **set_fields},
                location_slug=loc.slug, account_ids=[survivor["account_id"]],
            ))

    # ------------------------------------------------------------------
    def _propose_duplicate(self, loser: dict, survivor: dict, lm: LocationMatch | None,
                           reason_loc: Location | None) -> None:
        ev = self._base_evidence(lm, [(survivor, "survivor"), (loser, "duplicate")])
        if reason_loc is not None:
            ev["signals"] = _signals(reason_loc, loser, self.contacts_by_acct)
        ev["survivor_rules"] = SURVIVOR_RULES
        ev["notes"].append(
            f"Same facility as {survivor['account_id']} ({survivor['name']}, {survivor.get('parent_name') or 'no parent'}). "
            "Survivor chosen by: " + " > ".join(SURVIVOR_RULES) + ".")
        n_contacts = len(self.contacts_by_acct.get(loser["account_id"], []))
        if n_contacts:
            ev["notes"].append(f"Duplicate has {n_contacts} active contact(s); consider re-homing them to the survivor.")
        set_fields = {"duplicate_of_account": survivor["account_id"], "status": "Inactive"}
        if is_billing_protected(loser):
            ev["notes"].append("WARNING: duplicate has revenue AND open AR; billing may need it kept. Review carefully.")
        same_name = loser["name"].strip().lower() == survivor["name"].strip().lower()
        self._add(Proposal(
            kind="duplicate",
            title=(f"Duplicate: '{loser['name']}' ({loser.get('parent_name') or 'no parent'}) -> '{survivor['name']}'"
                   + (f" [{loser['account_id']} -> {survivor['account_id']}]" if same_name else "")),
            summary=f"Same address as {survivor['name']} ({survivor['account_id']}). Mark Inactive and point duplicate_of_account at the survivor.",
            confidence="high" if norm_street(loser["billing_street"]) == norm_street(survivor["billing_street"]) else "medium",
            actions=[update_action(loser, set_fields, self._note(
                f"Duplicate of {survivor['account_id']} ({survivor['name']}): same facility"
                + (f", {reason_loc.street}, {reason_loc.city}" if reason_loc else "")))],
            changes=change_rows(loser, set_fields),
            evidence=ev,
            key_material={"kind": "duplicate", "account": loser["account_id"], **set_fields},
            location_slug=lm.location.slug if lm else "",
            account_ids=[loser["account_id"], survivor["account_id"]],
        ))

    # ------------------------------------------------------------------
    def _propose_chow_link(self, old: dict, current: dict, ev: dict, loc_slug: str = "") -> None:
        """SOP for an existing successor record: keep the old account untouched, set chow_current_account."""
        owner_name = current.get("parent_name") or "no parent"
        set_fields = {"chow_current_account": current["account_id"]}
        ev["notes"].append("Billing hold applies, so the old account is left exactly as-is apart from "
                           "chow_current_account. The successor account already exists, so none is created.")
        self._add(Proposal(
            kind="chow_link",
            title=f"CHOW: '{old['name']}' ({old.get('parent_name') or 'no parent'}) -> '{current['name']}' ({owner_name})",
            summary=(f"Facility is now owned under {owner_name} (account {current['account_id']}). The old record has "
                     f"${old['lifetime_revenue']:,} revenue and ${old['outstanding_ar']:,} open AR, so it is preserved "
                     "and linked to the current account."),
            confidence="high",
            actions=[update_action(old, set_fields)],
            changes=change_rows(old, set_fields),
            evidence=ev,
            key_material={"kind": "chow_link", "account": old["account_id"], **set_fields},
            location_slug=loc_slug,
            account_ids=[old["account_id"], current["account_id"]],
        ))

    def _propose_for_unlisted(self, acct: dict, live: list[dict]) -> None:
        """A Bellhaven-parented account that no website location matched."""
        same_site = [
            o for o in live
            if o["account_id"] != acct["account_id"]
            and o.get("parent_id") not in ("", self.parent_id)
            and o["billing_state"] == acct["billing_state"]
            and streets_match(o["billing_street"], acct["billing_street"])
            and (norm_zip(o["billing_zip"]) == norm_zip(acct["billing_zip"])
                 or norm_city(o["billing_city"]) == norm_city(acct["billing_city"]))
        ]
        site_note = "Not listed on the Bellhaven website (all directory pages + linked pages crawled)."
        if same_site:
            new_owner = pick_survivor(same_site, None, "", self.contacts_by_acct)
            owner_name = new_owner.get("parent_name") or "another parent"
            ev = self._base_evidence(None, [(acct, "Bellhaven account (not on website)"), (new_owner, "new owner's account")])
            ev["sop"] = sop_check(acct)
            ev["notes"] += [site_note,
                            f"Another CRM account at the same address sits under {owner_name}: the facility appears to have been sold."]
            if is_billing_protected(acct):
                self._propose_chow_link(acct, new_owner, ev)
            else:
                self._propose_duplicate(acct, new_owner, None, None)
                self.proposals[-1].evidence["notes"] = ev["notes"] + self.proposals[-1].evidence["notes"]
                self.proposals[-1].evidence["sop"] = ev["sop"]
            return

        if acct.get("status") == "Needs Review":
            return  # already flagged; nothing new to say
        set_fields = {"status": "Needs Review"}
        ev = self._base_evidence(None, [(acct, "Bellhaven account (not on website)")])
        ev["notes"] += [site_note,
                        "No other CRM account exists at this address, so the new owner (if any) is unknown. "
                        "Parent is left unchanged; status + note flag it for a rep to verify (sold, closed, or renamed?)."]
        self._add(Proposal(
            kind="flag_not_on_site",
            title=f"Flag '{acct['name']}' ({acct['billing_city']}, {acct['billing_state']}): not on Bellhaven website",
            summary="Under the Bellhaven parent in CRM but absent from the website. Possibly divested or closed.",
            confidence="medium",
            actions=[update_action(acct, set_fields, self._note(
                "Not listed on Bellhaven website; ownership needs verification (divested/closed?). Parent left unchanged."))],
            changes=change_rows(acct, set_fields),
            evidence=ev,
            key_material={"kind": "flag_not_on_site", "account": acct["account_id"], **set_fields},
            account_ids=[acct["account_id"]],
        ))


@dataclass
class BuildResult:
    proposals: list[Proposal]
    matches: list[LocationMatch]
    parent_id: str

    def match_summary(self) -> list[dict]:
        out = []
        for lm in self.matches:
            out.append({
                "location": lm.location.to_dict(),
                "outcome": lm.outcome,
                "survivor": snapshot(lm.survivor) if lm.survivor else None,
                "accounts": [snapshot(c.account) for c in lm.candidates],
                "method": lm.candidates[0].method if lm.candidates else "",
                "signals": next((c.signals for c in lm.candidates if c.account is lm.survivor), []),
                "near_misses": lm.near_misses,
            })
        return out


def build_proposals(locations, accounts, contacts, parent_id, today=None) -> BuildResult:
    return ProposalBuilder(locations, accounts, contacts, parent_id, today).build()
