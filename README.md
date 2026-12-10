# Bellhaven CRM sync

Keeps the CRM's picture of **which facilities Bellhaven Senior Living owns** in line with
Bellhaven's own website. It runs daily, turns every discrepancy into a reviewable proposal with its
evidence, and writes to the CRM **only when a reviewer approves**.

```
 website ──scrape──▶ 35 locations ─┐
                                   ├─▶ match ─▶ proposals ─▶ review app ──approve──▶ CRM API
 CRM API ──read────▶ 121 accounts ─┘              │  ▲            │
                                                  ▼  │ reject     ▼
                                        SQLite ledger (decisions, audit log)
```

## Quick start

```bash
make install                      # venv + dependencies (Python 3.11+)
```

```bash
cp .env.example .env              # then put your sandbox token in .env
```

```bash
make run                          # scrape + match + queue proposals (read-only against the CRM)
```

```bash
make history                      # once per clone: load the first production run's 29 decisions
```

```bash
make serve                        # review app at http://127.0.0.1:5050
```

The ledger (`data/bhsync.db`) is git-ignored, so a fresh clone starts empty. `make history` imports the 29
decisions recorded in [`docs/RUN_LOG.md`](docs/RUN_LOG.md) from `docs/first_run_history.json`, so they show on the
Applied tab and are never re-proposed. Re-running it changes nothing. The default port is 5050 because macOS
reserves 5000 for AirPlay; use `python -m bhsync serve --port <n>` to change it.

`make test` runs the test suite. It uses an in-memory fake CRM seeded from a snapshot of the sandbox and
needs no network or token.

## How it works

| Step | Module | Notes |
|---|---|---|
| Scrape | `bhsync/scraper.py` | Crawls *every internal page*, not just the paginated directory, and collects every `/communities/<slug>` link. The directory lists 34 communities, but the homepage says 35: **Bellhaven Meadows of Findlay** is linked only from a homepage announcement. Detail pages provide name, street, city, state, zip, care offerings, phone and administrator. |
| Read CRM | `bhsync/crm.py` | Paginated reads of all accounts and contacts. Contacts are used only as evidence. |
| Match | `bhsync/matcher.py` | Address-first matching, duplicate clusters, then a diff against the website. Details below. |
| Queue | `bhsync/store.py` | Each proposal has a deterministic **idempotency key**. Decided keys are never queued again. |
| Triage | `bhsync/triage.py` | Puts each proposal in a review lane (careful, standard, quick check) from facts already on it, with the reasons shown. It orders the queue and never decides anything. |
| Review | `bhsync/app.py` | A queue sorted by lane. A side panel per proposal shows the field diff, the website record next to the CRM record(s), match signals, rejected look-alikes, the billing SOP check, a read-only CRM check and the exact API calls. |
| Apply | `bhsync/executor.py` | The only code that writes. It runs a preflight staleness check, guarded creates and post-write verification. |

### Matching approach

1. **Identity is the physical address, not the name.** When facilities change hands they get
   renamed (for example, *Riverbend Manor Care Center* became *Bellhaven of Chagrin Falls*), but the
   building stays where it is. A CRM account is treated as the same facility when the normalized
   street matches and the zip or city agrees. Normalization handles `Northwest Sylvania Avenue` = `NW Sylvania Ave`,
   `Barks Road West` = `Barks Rd W`, `Wilmington Pk` = `Wilmington Pike`, and the house number must be equal.
2. **Name fallback, used only when the CRM has no usable street** (a PO box or a blank). The
   account must be in the same city and state and have a near-identical name (≥ 90/100). This is how
   *Bellhaven of Ashtabula* (`PO Box 517`) matches.
3. **Look-alikes are rejected and shown as evidence.** *Union Square Senior Living* has the same city
   and zip but a different street, *Amberly Manor* is in Colorado, and *Bellhaven of New Carlisle* is
   a different town from *Carlisle, PA*. Each appears on the card under "Rejected candidates" with the reason.
4. **Several accounts at one address form a duplicate cluster.** One survivor is chosen by a fixed
   ranking: already under the correct parent > has billing history > Active > phone matches the website
   > the website's administrator is a contact on it > street spelled exactly as on the website > closest name >
   lowest id. The other accounts are proposed as duplicates of the survivor.
5. **The survivor is diffed against the website.** The checks cover the parent (applying the CHOW SOP),
   the name, the address fields, the care type and the status.
6. **Bellhaven accounts that are missing from the website** are checked for another account at the same
   address under a different parent, which means the facility was sold. Otherwise they are flagged
   `Needs Review`.

### Proposal kinds

| Kind | Writes |
|---|---|
| `reparent` | `parent_id` → Bellhaven. Used only when the account has no revenue history or no open AR. |
| `chow` | Wrong parent **and** revenue > 0 **and** AR > 0. `POST` a new account under Bellhaven built from the website data, then set `chow_current_account` on the old account. The old account is otherwise left exactly as it is: no rename, no field fixes. |
| `chow_link` | The successor account already exists, so the old account gets only `chow_current_account`. |
| `duplicate` | `duplicate_of_account` → survivor and `status` → `Inactive` on the losing copy. |
| `rename` | `name` → the website name. Labelled *(cosmetic)* when the names differ only in spelling ("Centre" vs "Center", "&" vs "and"). |
| `fix_fields` | Street, city, state, zip or care type where the website disagrees. Abbreviations alone never trigger this. |
| `create` | A new account under Bellhaven for a website location with no CRM match. |
| `flag_not_on_site` | `status` → `Needs Review` plus a note. The parent is left unchanged because the new owner is unknown. |
| `reactivate` | `status` → `Active` for a matched account that is Inactive or Needs Review. |

Every write appends a dated line to the account's `note`, for example `[bhsync 2026-12-04] Duplicate of 001…`,
so a rep looking at the account in the CRM can see why it changed.

### The billing (CHOW) SOP

- **Tiffin** and **Marietta** sit under Cedar Trail with revenue history **and** open AR, so they get the
  `chow` proposal: a new Bellhaven account is created and the old account is left as-is apart from
  `chow_current_account`.
- **Lima** has revenue but AR = 0, **Findlay** has revenue but AR = 0 and no parent, and **Zanesville** and
  **Kettering** have no revenue. All four are re-parented in place.
- **Sandusky** is under Bellhaven in the CRM but missing from the website. *Millstone Care of Sandusky*
  exists at the same address under Millstone Health Partners, so the facility was sold. Sandusky has
  revenue **and** AR, so it keeps its parent and its record, and gets `chow_current_account` pointing at
  the existing Millstone account. No third account is created.
- Akron, Defiance and Meadville have revenue and AR but are already under Bellhaven, so nothing is proposed for them.
- The safeguard also works the other way: a billing-protected old-owner record found inside a duplicate
  cluster is CHOW-linked, never inactivated.

## Safety and re-run guarantees

- **The pipeline never writes.** `make run` only reads the website and the CRM.
- **Re-runs are idempotent.** A proposal's key is a hash of *what* it changes: kind, account and
  target values. A re-run that generates an already-approved or already-rejected key skips it. A key that
  is still pending is refreshed with the latest snapshot. A pending proposal that is no longer generated
  becomes `obsolete`, because someone fixed it by hand. After approval the CRM itself reflects the change,
  so the matcher stops generating it. Accounts with `duplicate_of_account` or `chow_current_account` set
  count as resolved and are excluded from matching.
- **Preflight staleness check.** Before writing, every account is re-read and the fields being changed
  must still hold the values the reviewer saw. Otherwise the proposal is marked `stale` and nothing is written.
- **Guarded creates.** If a live account already exists at that address under the target parent, the
  create is refused. If a CHOW's create succeeds but the link step fails, the created id is recorded and
  the retry reuses it.
- **Scrape sanity guard.** If any page fails to load or parse, or the scrape returns fewer than 80% of
  the locations from the last good run, the run aborts. A website outage must never turn into
  "flag the whole portfolio as gone".
- **Reopen.** A rejected proposal can be reopened by a person. The pipeline never does this.

## The review app

`make serve`, then open http://127.0.0.1:5050. The layout follows the lead dashboard from the Tedlar case
study: a pipeline strip showing how far the last run got, one band of figures, tabs with counts, a filter bar,
a table, and a detail drawer. Light and dark themes are both supported.

**Triage lanes** (`bhsync/triage.py`) give every proposal review points from facts already on it:

| Points | Lane | Typical proposals |
|---|---|---|
| 4+ | **Careful review** | CHOWs and CHOW links with open AR; a re-parent of a location found outside the directory |
| 2–3 | **Standard** | Re-parents, duplicates, creates, substantive renames, field fixes |
| 0–1 | **Quick check** | Cosmetic renames (spelling or abbreviation only) |

Points come from the kind of change (+0 to +3), medium or low match confidence (+1/+2), open AR or billing
history on a touched account (+1), 3+ CRM writes (+1), a disagreeing address signal (+1), and a website
listing outside the community directory (+1). The panel lists each reason with its points. The queue is
sorted careful → standard → quick, so the riskiest changes are reviewed first and the cosmetic ones collect
at the bottom.

**Workflow features**

- **Read-only CRM check.** *Check CRM now* in a proposal, or *Check all against CRM* in the toolbar, runs the
  same preflight that Approve runs first, without writing or changing any status. You learn a proposal has
  gone stale before you click Approve, not after.
- **Keyboard review.** <kbd>J</kbd>/<kbd>K</kbd> move through the queue, <kbd>Enter</kbd> opens a
  proposal, <kbd>A</kbd> or <kbd>R</kbd> arms Approve or Reject, and a second <kbd>Enter</kbd> confirms.
  <kbd>C</kbd> runs the CRM check, <kbd>/</kbd> searches, and <kbd>?</kbd> lists every shortcut. After a
  decision the drawer opens the next pending proposal in the same order.
- **Batch decisions.** Tick proposals, or use *Select quick checks*, then *Approve selected*. A confirmation
  lists every item and the total number of writes. Each proposal still goes through its own preflight, write,
  verification and audit entry.
- **Search and filters** by text (title, account name, CRM id, community slug), lane and kind. Filters live in
  the URL, so a filtered view can be bookmarked, and *Export CSV* downloads exactly the rows on screen.
- **Activity** is the audit log across all proposals: proposed, imported, applied, rejected, failed, stale and
  reopened, with reviewer and comment.
- **Website locations** lists every scraped community with its outcome, the matched CRM account(s), each match
  signal, and links to the proposals that came from it.

Every page still works without JavaScript; the script adds the drawer, instant filtering and the keyboard
layer on top.

## What the first run proposes (31)

| | Accounts |
|---|---|
| CHOW (new account) | Bellhaven of Tiffin, Bellhaven of Marietta (Cedar Trail, open AR) |
| CHOW link | Bellhaven of Sandusky → Millstone Care of Sandusky |
| Re-parent | Bellhaven Crossings of Lima (Harborview), Cedar Trail of Zanesville, Kettering Care Centre (Harborview), Bellhaven Meadows of Findlay (no parent) |
| Duplicates (7) | Harborview copies of Port Clinton and Erie, Cedar Trail and Harborview copies of Monroe, 2 of 3 Kettering records, a second Owosso record |
| Rename, outdated (5) | Riverbend Manor Care Center → Bellhaven of Chagrin Falls, Sunny Acres Retirement Home → Bellhaven Willow Creek, Chesterton Senior Commons → Bellhaven of Chesterton, Cedar Trail of Zanesville → Bellhaven of Zanesville, Kettering Care Centre → Bellhaven of Kettering |
| Rename, cosmetic (4) | Grove City, Sycamore Ridge, Arbors Dayton, Ashland |
| Field fixes | Ashtabula street (PO Box → 3156 W Prospect Rd), Portsmouth zip (45626 → 45662, transposed digits) |
| Create | Bellhaven of Batavia, Bellhaven of Carlisle, Amberly Manor (Hudson OH), Bellhaven at Union Square |
| Flag: not on website | Bellhaven Care Center of Alliance, Bellhaven of Coldwater |

**Applied:** 29 of these are now in the sandbox CRM; 2 are left pending for the recorded demo. See
[`docs/RUN_LOG.md`](docs/RUN_LOG.md) for every decision, the created account ids, and an end-state audit read
back from the CRM.

The other 12 locations match cleanly. The **All website locations** page lists all 35 with their signals.
The test suite approves all 31 against the fake CRM and asserts that the next run proposes **nothing** and that
every location ends with exactly one current account under Bellhaven.

### Judgement calls

- **Kettering** has three records (no parent, Cedar Trail, Harborview), none of them under Bellhaven and none
  with revenue or contacts. They are interchangeable, and the fixed ranking (exact street, then closest
  name) picks *Kettering Care Centre*. The rule is deterministic and explained on the card.
- **Owosso** has two Bellhaven records. The survivor is the one whose phone matches the website and whose
  contact is the website's listed administrator. The loser's contact (an Admissions Director) is noted on
  the card for re-homing.
- **Alliance and Coldwater** are flagged `Needs Review` rather than re-parented or inactivated. Missing
  from the website doesn't tell us who owns them now, so a person should check.
- **Cosmetic renames** align the CRM name with the operator's own spelling. They are separate proposals, so a
  reviewer who sees them as noise can reject them without blocking anything else.

## Scheduling

- `deploy/crontab`: a daily 5:17am run on the host that serves the review app, so both share `data/bhsync.db`.
  It uses `flock` to prevent overlapping runs.
- `.github/workflows/daily-sync.yml`: the same job on GitHub Actions. It carries the ledger between runs
  with `actions/cache` and uploads the queue report. Set the `BELLHAVEN_API_TOKEN` secret. In production
  the ledger would live in shared storage so the hosted review app and the job see the same decisions.

## Project layout and where to change things

```
bhsync/
  scraper.py     crawl + parse the website             (change here if the site layout changes)
  normalize.py   street/name/phone/care-type rules      (add a street suffix or name abbreviation here)
  matcher.py     matching, survivor ranking, proposals  (thresholds at the top; one _propose_* method per kind)
  proposals.py   proposal model, idempotency key, labels
  executor.py    the only CRM-writing code
  store.py       SQLite ledger + audit log
  pipeline.py    one run, with the scrape guards
  triage.py      review lanes: points and reasons per proposal (thresholds and weights at the top)
  app.py         review app (templates/ and static/)
  history.py     import decisions recorded elsewhere (docs/first_run_history.json)
tests/           fake CRM + website fixtures, ground-truth matcher tests, end-to-end re-run tests
deploy/crontab, .github/workflows/daily-sync.yml
```

## What I'd build next

- Re-home contacts from a duplicate to its survivor as part of the duplicate proposal.
- Corporate hierarchy: Harborview Care Group and Cedar Trail have been absorbed, so propose linking or
  annotating those parent accounts.
- Run the same pipeline across every parent company with a per-operator scraper config, and use a shared
  Postgres ledger for a hosted review app with SSO and named reviewers.
- Alert when a run aborts, and add a weekly digest of decisions.
- Learn the triage weights from reviewer decisions, e.g. lower a kind's points once reviewers have approved it unchanged many times.
- Propose phone-number corrections. Today a phone that differs from the website shows as a ✗ match signal
  and helps pick the survivor among duplicates, but it is never proposed as a change.
