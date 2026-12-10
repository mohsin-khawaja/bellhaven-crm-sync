"""Triage: the workflow layer on top of the review queue.

Every proposal is put in a review lane computed only from facts already on it: what kind of change
it is, how confident the match was, how much billing history the touched accounts carry, how many
CRM writes it makes, and whether any address signal disagreed. The lane sets the queue order and
which proposals can sensibly be cleared together; the reasons are shown beside it so a reviewer
can see why. Nothing here approves anything: it only decides what a human looks at first.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Lane order is queue order: the changes that most need a fresh pair of eyes come first, and the
# cosmetic ones collect at the bottom, where they can be cleared in one pass.
LANES = {
    "careful": {"label": "Careful review", "order": 0, "tone": "caution",
                "hint": "Ownership, billing or record creation is involved. Read the evidence in full."},
    "standard": {"label": "Standard", "order": 1, "tone": "info",
                 "hint": "A real change to one account. Check the diff and the match signals."},
    "quick": {"label": "Quick check", "order": 2, "tone": "good",
              "hint": "Cosmetic or low-impact. Confirm the diff; safe to clear in a batch."},
}

# kind -> (points, why it matters). Renames are split below into cosmetic and substantive.
KIND_RISK = {
    "chow": (3, "Change of ownership: creates a successor account and links the old one"),
    "chow_link": (3, "Links an ownership change between two existing accounts"),
    "create": (2, "Creates a new CRM account"),
    "reparent": (2, "Moves the account to a different parent"),
    "duplicate": (2, "Marks an account inactive as a duplicate"),
    "flag_not_on_site": (2, "Flags a Bellhaven account that is missing from the website"),
    "reactivate": (2, "Reactivates an inactive account"),
    "fix_fields": (1, "Corrects an address or contact field"),
    "rename": (2, "Renames the account"),
}
CONFIDENCE_RISK = {"high": 0, "medium": 1, "low": 2}
ADDRESS_SIGNALS = {"Street address", "City / state", "Zip"}


@dataclass
class Reason:
    text: str
    points: int


@dataclass
class Triage:
    lane: str
    label: str
    tone: str
    hint: str
    points: int
    reasons: list[Reason] = field(default_factory=list)
    writes: int = 0
    creates: bool = False
    revenue: float = 0.0
    open_ar: float = 0.0
    signals_ok: int = 0
    signals_total: int = 0

    @property
    def order(self) -> int:
        return LANES[self.lane]["order"]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["order"] = self.order
        return d


def _money(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _lane(points: int) -> str:
    if points >= 4:
        return "careful"
    if points >= 2:
        return "standard"
    return "quick"


def assess(proposal: dict) -> Triage:
    """Score one proposal. Deterministic: the same proposal always lands in the same lane."""
    reasons: list[Reason] = []
    kind = proposal["kind"]
    ev = proposal.get("evidence") or {}

    if kind == "rename" and "(cosmetic)" in proposal.get("title", ""):
        reasons.append(Reason("Cosmetic rename: spelling or abbreviation only", 0))
    else:
        pts, why = KIND_RISK.get(kind, (2, f"{kind} change"))
        reasons.append(Reason(why, pts))

    conf = proposal.get("confidence", "high")
    if CONFIDENCE_RISK.get(conf, 2):
        reasons.append(Reason(f"{conf.capitalize()} match confidence", CONFIDENCE_RISK.get(conf, 2)))

    accounts = ev.get("accounts") or []
    revenue = max((_money(a.get("lifetime_revenue")) for a in accounts), default=0.0)
    open_ar = max((_money(a.get("outstanding_ar")) for a in accounts), default=0.0)
    if open_ar > 0:
        reasons.append(Reason(f"Touches an account with ${open_ar:,.0f} open AR", 1))
    elif revenue > 0:
        reasons.append(Reason(f"Touches an account with ${revenue:,.0f} billing history", 1))

    actions = proposal.get("actions") or []
    writes = len(actions)
    if writes >= 3:
        reasons.append(Reason(f"Makes {writes} CRM writes", 1))

    signals = ev.get("signals") or []
    off = [s["label"] for s in signals if s.get("label") in ADDRESS_SIGNALS and s.get("ok") is False]
    if off:
        reasons.append(Reason("Address signal disagrees: " + ", ".join(off), 1))

    loc = ev.get("location") or {}
    if loc and loc.get("in_directory") is False:
        reasons.append(Reason("Website lists it outside the community directory", 1))

    points = sum(r.points for r in reasons)
    lane = _lane(points)
    meta = LANES[lane]
    return Triage(
        lane=lane, label=meta["label"], tone=meta["tone"], hint=meta["hint"], points=points,
        reasons=reasons, writes=writes, creates=any(a.get("op") == "create" for a in actions),
        revenue=revenue, open_ar=open_ar,
        signals_ok=sum(1 for s in signals if s.get("ok") is True),
        signals_total=sum(1 for s in signals if s.get("ok") is not None),
    )


def lane_counts(triaged: list[dict]) -> dict[str, int]:
    counts = {lane: 0 for lane in LANES}
    for p in triaged:
        counts[p["triage"].lane] += 1
    return counts
