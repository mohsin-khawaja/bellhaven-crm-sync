# First production run: 2026-12-04

Run against the sandbox CRM by Claude Code at Mohsin's direction, through the same executor the review app uses
(preflight staleness check → write → re-read verification on every proposal).

- Website: 35 locations (directory lists 34; *Bellhaven Meadows of Findlay* is linked only from the homepage).
- CRM before: 121 accounts. After: 127 (6 created: 4 new locations + 2 CHOW successors).
- Proposals: 31 generated, **29 approved and applied**, 2 left pending on purpose for the recorded demo (see below).
- Re-run after applying: 0 new proposals; only the 2 held-back items are re-surfaced. Approved items are not re-proposed.

## Decisions

These decisions are also in [`first_run_history.json`](first_run_history.json). Run `make history` (or
`python -m bhsync import-history`) once in a fresh clone to load them into the local ledger and the review app.

| # | Kind | Proposal | Status | Created |
|---|---|---|---|---|
| 1 | create | Create 'Amberly Manor' under Bellhaven Senior Living (Parent Account) | applied | 001CAD50F9850D09EA |
| 2 | rename | Rename 'Bellhaven of Sycamore Ridge' -> 'Bellhaven at Sycamore Ridge' (cosmetic) | pending |  |
| 3 | create | Create 'Bellhaven at Union Square' under Bellhaven Senior Living (Parent Account) | applied | 0014D62A7B0DAFFE34 |
| 4 | reparent | Re-parent 'Bellhaven Crossings of Lima': Harborview Care Group (Parent Account) -> Bellhaven Senior Living (Parent Account) | pending |  |
| 5 | duplicate | Duplicate: 'Cedar Trail of Monroe' (Cedar Trail Communities (Parent Account)) -> 'Bellhaven Gardens of Monroe' | applied |  |
| 6 | duplicate | Duplicate: 'Monroe Gardens Care Center' (Harborview Care Group (Parent Account)) -> 'Bellhaven Gardens of Monroe' | applied |  |
| 7 | rename | Rename 'Bellhaven Health Care Center of Ashland' -> 'Bellhaven Healthcare Centre of Ashland' (cosmetic) | applied |  |
| 8 | reparent | Re-parent 'Bellhaven Meadows of Findlay': (no parent) -> Bellhaven Senior Living (Parent Account) | applied |  |
| 9 | fix_fields | Correct billing_street on 'Bellhaven of Ashtabula' | applied |  |
| 10 | create | Create 'Bellhaven of Batavia' under Bellhaven Senior Living (Parent Account) | applied | 00177683785FEB430E |
| 11 | create | Create 'Bellhaven of Carlisle' under Bellhaven Senior Living (Parent Account) | applied | 001EB2D0A9A34DA434 |
| 12 | rename | Rename 'Riverbend Manor Care Center' -> 'Bellhaven of Chagrin Falls' | applied |  |
| 13 | rename | Rename 'Chesterton Senior Commons' -> 'Bellhaven of Chesterton' | applied |  |
| 14 | duplicate | Duplicate: 'Kettering Nursing & Rehabilitation' (no parent) -> 'Kettering Care Centre' | applied |  |
| 15 | duplicate | Duplicate: 'Kettering Senior Campus' (Cedar Trail Communities (Parent Account)) -> 'Kettering Care Centre' | applied |  |
| 16 | reparent | Re-parent 'Kettering Care Centre': Harborview Care Group (Parent Account) -> Bellhaven Senior Living (Parent Account) | applied |  |
| 17 | rename | Rename 'Kettering Care Centre' -> 'Bellhaven of Kettering' | applied |  |
| 18 | chow | CHOW: 'Bellhaven of Marietta' moves from Cedar Trail Communities (Parent Account) to Bellhaven Senior Living (Parent Account) | applied | 0018421A62DF6ACA47 |
| 19 | duplicate | Duplicate: 'Bellhaven of Owosso' (Bellhaven Senior Living (Parent Account)) -> 'Bellhaven of Owosso' [001QU150PM4Z15UA71 -> 001EGU7BMJ942ZTRE6] | applied |  |
| 20 | duplicate | Duplicate: 'Harborview Nursing & Rehab of Port Clinton' (Harborview Care Group (Parent Account)) -> 'Bellhaven of Port Clinton' | applied |  |
| 21 | fix_fields | Correct billing_zip on 'Bellhaven of Portsmouth' | applied |  |
| 22 | chow | CHOW: 'Bellhaven of Tiffin' moves from Cedar Trail Communities (Parent Account) to Bellhaven Senior Living (Parent Account) | applied | 001AEE6FA345B21AF7 |
| 23 | reparent | Re-parent 'Cedar Trail of Zanesville': Cedar Trail Communities (Parent Account) -> Bellhaven Senior Living (Parent Account) | applied |  |
| 24 | rename | Rename 'Cedar Trail of Zanesville' -> 'Bellhaven of Zanesville' | applied |  |
| 25 | rename | Rename 'Bellhaven Rehab and Nursing of Grove City' -> 'Bellhaven Rehabilitation & Nursing of Grove City' (cosmetic) | applied |  |
| 26 | duplicate | Duplicate: 'Harborview Shores of Erie' (Harborview Care Group (Parent Account)) -> 'Bellhaven Shores of Erie' | applied |  |
| 27 | rename | Rename 'Sunny Acres Retirement Home' -> 'Bellhaven Willow Creek' | applied |  |
| 28 | rename | Rename 'Arbors at Bellhaven Dayton' -> 'The Arbors at Bellhaven - Dayton' (cosmetic) | applied |  |
| 29 | flag_not_on_site | Flag 'Bellhaven Care Center of Alliance' (Alliance, OH): not on Bellhaven website | applied |  |
| 30 | flag_not_on_site | Flag 'Bellhaven of Coldwater' (Coldwater, MI): not on Bellhaven website | applied |  |
| 31 | chow_link | CHOW: 'Bellhaven of Sandusky' (Bellhaven Senior Living (Parent Account)) -> 'Millstone Care of Sandusky' (Millstone Health Partners (Parent Account)) | applied |  |

Held for the demo: **#4** (re-parent Lima: shows the billing SOP check, revenue $47,000 / AR $0 → re-parent in place)
and **#2** (cosmetic rename, Sycamore Ridge: reasonable to reject on camera, then *Reopen* and approve).

## End-state audit (read back from the CRM, independent of the matcher)

One *current* account (Active, not a duplicate, not superseded by a CHOW) per website location, under the Bellhaven parent, named as on the website.

| Website location | Current account | Parent | Clean | Other records at this address |
|---|---|---|---|---|
| Amberly Manor | 001CAD50F9850D09EA | Bellhaven Senior Living | ✓ |  |
| Bellhaven Court of Altoona | 0011D2P3CWSHMF81C8 | Bellhaven Senior Living | ✓ |  |
| Bellhaven Crossings of Lima | 001LGFPBJY4N9MB6KL | Harborview Care Group | ✗ |  |
| Bellhaven Gardens of Monroe | 001U1750VLVJAGG1S5 | Bellhaven Senior Living | ✓ | 0011AB44D05WLA9HTX (dup→001U1750VLVJAGG1S5), 00159PL81N38KM4FHM (dup→001U1750VLVJAGG1S5) |
| Bellhaven Healthcare Centre of Ashland | 001RJ0D7Z5MAZN5HX5 | Bellhaven Senior Living | ✓ |  |
| Bellhaven Meadows of Findlay | 001UKEFGADQ8YCZ4YM | Bellhaven Senior Living | ✓ |  |
| Bellhaven Rehabilitation & Nursing of Grove City | 001TZCSTBZFM6K5BGN | Bellhaven Senior Living | ✓ |  |
| Bellhaven Shores of Erie | 001CVBBCSDM7YHN220 | Bellhaven Senior Living | ✓ | 001BLYF02K97SZLZHH (dup→001CVBBCSDM7YHN220) |
| Bellhaven Terrace of Akron | 0019Y4J61ZBG4R00CD | Bellhaven Senior Living | ✓ |  |
| Bellhaven Willow Creek | 0017MN2JYAJBDS8WQZ | Bellhaven Senior Living | ✓ |  |
| Bellhaven Woods of Toledo | 0014DHACE6WQU3RMM5 | Bellhaven Senior Living | ✓ |  |
| Bellhaven at Sycamore Ridge | 00191H7JR16471SZ34 | Bellhaven Senior Living | ✗ |  |
| Bellhaven at Union Square | 0014D62A7B0DAFFE34 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Ashtabula | 001NXP9X46CWEPSLSV | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Batavia | 00177683785FEB430E | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Carlisle | 001EB2D0A9A34DA434 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Chagrin Falls | 001RJU1X4NBWC1Q0G7 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Chesterton | 0013NUZQHQUEZ8DXEG | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Defiance | 001R4PXTUD9R6FNN8V | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Goshen | 001JQER1RMYKNRLNME | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Kalamazoo | 001NSHWKQD0YJLPQ20 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Kettering | 001WR41PYNWXCAE2X4 | Bellhaven Senior Living | ✓ | 0016KTS1UAWBRXS09J (dup→001WR41PYNWXCAE2X4), 001B7XZAA3AFALS9GP (dup→001WR41PYNWXCAE2X4) |
| Bellhaven of Maplewood | 001L3LGR6W69J8DYYV | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Marietta | 0018421A62DF6ACA47 | Bellhaven Senior Living | ✓ | 001A34WFSUYHCRBLFT (CHOW→0018421A62DF6ACA47) |
| Bellhaven of Marion | 0015L38R1Z5947ZZP7 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Meadville | 001KC1NG7EZDEKKA3T | Bellhaven Senior Living | ✓ |  |
| Bellhaven of New Carlisle | 001AQGPZ5G5VRES536 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Owosso | 001EGU7BMJ942ZTRE6 | Bellhaven Senior Living | ✓ | 001QU150PM4Z15UA71 (dup→001EGU7BMJ942ZTRE6) |
| Bellhaven of Port Clinton | 001UELXDAKFRKB8932 | Bellhaven Senior Living | ✓ | 001JD2MWRA74LTSN24 (dup→001UELXDAKFRKB8932) |
| Bellhaven of Portsmouth | 001CF3LDWVRGL09P4F | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Saline | 001MVVAPY6U5TVYRC4 | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Tiffin | 001AEE6FA345B21AF7 | Bellhaven Senior Living | ✓ | 001U6RW32TY0WSXZZB (CHOW→001AEE6FA345B21AF7) |
| Bellhaven of Wooster | 001W5G121A7SMRP58M | Bellhaven Senior Living | ✓ |  |
| Bellhaven of Zanesville | 001H1JMVZWP46D5VUF | Bellhaven Senior Living | ✓ |  |
| The Arbors at Bellhaven - Dayton | 0010KJFP601YNTZVDA | Bellhaven Senior Living | ✓ |  |

Not clean: Bellhaven Crossings of Lima, Bellhaven at Sycamore Ridge (these are the 2 proposals held for the demo).

CHOW old accounts (left exactly as they were apart from `chow_current_account`):

- Bellhaven of Marietta `001A34WFSUYHCRBLFT` (Cedar Trail Communities (Parent Account), revenue $51,250, AR $3,800) → `0018421A62DF6ACA47`; other fields changed: none
- Bellhaven of Sandusky `001SXSF4ELF0Z2LGDM` (Bellhaven Senior Living (Parent Account), revenue $130,000, AR $5,200) → `0017JP8Z1UQ763BVK3`; other fields changed: none
- Bellhaven of Tiffin `001U6RW32TY0WSXZZB` (Cedar Trail Communities (Parent Account), revenue $84,000, AR $12,400) → `001AEE6FA345B21AF7`; other fields changed: none

Flagged `Needs Review` (under Bellhaven in CRM, not on the website, no new owner found): Bellhaven Care Center of Alliance, Bellhaven of Coldwater.
