from bhsync.normalize import (
    is_po_box, map_care_types, name_key, norm_street, norm_zip, streets_match,
)


def test_street_normalization_handles_suffixes_and_directionals():
    assert norm_street("4850 Northwest Sylvania Avenue") == norm_street("4850 NW Sylvania Ave")
    assert norm_street("199 Barks Road West") == norm_street("199 Barks Rd W")
    assert norm_street("3313 Wilmington Pk") == norm_street("3313 Wilmington Pike")
    assert norm_street("1250 Northwest Franklin St") == norm_street("1250 NW Franklin Street")


def test_streets_match_requires_same_house_number():
    assert streets_match("210 Orchard Lane", "210 Orchard Ln")
    assert not streets_match("118 Union Square Dr", "240 Market St")
    assert not streets_match("210 Orchard Lane", "211 Orchard Lane")


def test_po_box_detection():
    assert is_po_box("PO Box 517")
    assert is_po_box("P.O. Box 9")
    assert not is_po_box("3156 W Prospect Rd")


def test_cosmetic_name_variants_share_a_key():
    assert name_key("Bellhaven Health Care Center of Ashland") == name_key("Bellhaven Healthcare Centre of Ashland")
    assert name_key("Bellhaven Rehab and Nursing of Grove City") == name_key("Bellhaven Rehabilitation & Nursing of Grove City")
    assert name_key("Arbors at Bellhaven Dayton") == name_key("The Arbors at Bellhaven - Dayton")
    assert name_key("Bellhaven of Carlisle") != name_key("Bellhaven of New Carlisle")


def test_care_type_mapping_and_zip():
    assert map_care_types(["Assisted Living", "Memory Support"]) == ["Assisted Living", "Memory Care"]
    assert map_care_types(["Short-Term Rehabilitation & Nursing"]) == ["Skilled Nursing"]
    assert norm_zip("45662-1234") == "45662"
