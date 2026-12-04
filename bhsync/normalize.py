"""Normalization helpers for addresses, names, phones and care types.

Facilities rarely move but are frequently renamed when they change hands, so the
street address is the primary identity signal and the name is secondary.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

STREET_SUFFIXES = {
    "street": "st", "str": "st",
    "avenue": "ave", "av": "ave",
    "road": "rd",
    "drive": "dr",
    "lane": "ln",
    "boulevard": "blvd",
    "court": "ct",
    "place": "pl",
    "parkway": "pkwy",
    "highway": "hwy",
    "circle": "cir",
    "terrace": "ter",
    "square": "sq",
    "pk": "pike", "pke": "pike",
}
DIRECTIONALS = {
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
}

# Website care offerings -> CRM care_type picklist values.
CARE_TYPE_MAP = {
    "assisted living": "Assisted Living",
    "memory support": "Memory Care",
    "memory care": "Memory Care",
    "short-term rehabilitation & nursing": "Skilled Nursing",
    "skilled nursing": "Skilled Nursing",
    "independent living": "Independent Living",
}

_PO_BOX = re.compile(r"^\s*p\.?\s*o\.?\s*box\b", re.I)


def _tokens(text: str) -> list[str]:
    text = (text or "").lower().replace("&", " and ")
    return re.findall(r"[a-z0-9]+", text)


def norm_street(street: str) -> str:
    """'4850 Northwest Sylvania Avenue' -> '4850 nw sylvania ave'."""
    out = []
    for tok in _tokens(street):
        tok = DIRECTIONALS.get(tok, tok)
        tok = STREET_SUFFIXES.get(tok, tok)
        out.append(tok)
    return " ".join(out)


def street_number(street: str) -> str:
    toks = _tokens(street)
    return toks[0] if toks and toks[0].isdigit() else ""


def is_po_box(street: str) -> bool:
    return bool(_PO_BOX.match(street or ""))


def has_physical_street(street: str) -> bool:
    return bool(street_number(street)) and not is_po_box(street)


def streets_match(a: str, b: str) -> bool:
    """Same building: identical normalized street, or same house number + near-identical street name."""
    na, nb = norm_street(a), norm_street(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    num_a, num_b = street_number(a), street_number(b)
    if not num_a or num_a != num_b:
        return False
    rest_a, rest_b = na[len(num_a):].strip(), nb[len(num_b):].strip()
    return fuzz.ratio(rest_a, rest_b) >= 90


def norm_zip(z: str) -> str:
    m = re.match(r"\s*(\d{5})", z or "")
    return m.group(1) if m else ""


def norm_phone(p: str) -> str:
    digits = re.sub(r"\D", "", p or "")
    return digits[-10:] if len(digits) >= 10 else digits


def norm_city(c: str) -> str:
    return " ".join(_tokens(c))


# --- names -----------------------------------------------------------------

_NAME_EXPANSIONS = {
    "rehab": "rehabilitation",
    "centre": "center",
    "ctr": "center",
    "mt": "mount",
    "st": "saint",
}
_NAME_STOPWORDS = {"the", "of", "at", "and", "a"}


def name_key(name: str) -> str:
    """Canonical form used to decide whether two names differ only cosmetically.

    'Bellhaven Health Care Center of Ashland' and 'Bellhaven Healthcare Centre of Ashland'
    both become 'bellhaven healthcare center ashland'.
    """
    text = (name or "").lower().replace("health care", "healthcare")
    toks = [_NAME_EXPANSIONS.get(t, t) for t in _tokens(text)]
    return " ".join(t for t in toks if t not in _NAME_STOPWORDS)


def name_similarity(a: str, b: str) -> float:
    """0-100 token-set similarity of canonical names."""
    return float(fuzz.token_set_ratio(name_key(a), name_key(b)))


def map_care_types(offerings: list[str]) -> list[str]:
    out = []
    for o in offerings:
        mapped = CARE_TYPE_MAP.get(o.strip().lower())
        if mapped and mapped not in out:
            out.append(mapped)
    return out
