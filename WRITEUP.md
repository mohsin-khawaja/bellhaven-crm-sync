# Writeup (draft: edit before submitting)

## Matching approach

The core decision is that **a facility's identity is its physical address, not its name.** Ownership
changes are exactly when names change (Riverbend Manor Care Center → Bellhaven of Chagrin Falls, Cedar Trail
of Zanesville → Bellhaven of Zanesville), so name-first matching fails in precisely the cases that matter.
Street addresses are normalized for suffixes, directionals and house numbers, then compared within the same
zip or city. Names are used only as a fallback when the CRM has no usable street (a PO box), and as evidence.

The data contains several deliberate look-alikes, and the matcher rejects each one with a stated reason
that the reviewer can see: Union Square Senior Living (same city, different street), Amberly Manor
(same name, Colorado), Bellhaven of New Carlisle vs. Carlisle PA, and Maplewood Senior Care Center.

When several accounts share an address, a fixed and explainable ranking picks the survivor. It prefers an
account already under the right parent, then one with billing history, an Active status, a phone that
matches the website, the website's administrator as a contact, and so on. The others become duplicates
(`duplicate_of_account` + Inactive).

The scraper crawls every internal page instead of only the paginated directory. The directory says
"34 communities listed" while the homepage says 35, and the 35th (Bellhaven Meadows of Findlay, an
orphan account with no parent) is linked only from a homepage announcement.

**Billing SOP.** Before any parent change the tool checks `lifetime_revenue` and `outstanding_ar`.
Tiffin and Marietta (Cedar Trail, revenue + open AR) get a new account under Bellhaven, and the old
account is left untouched except for `chow_current_account`. Lima and Findlay (revenue but no AR),
Zanesville and Kettering (no revenue) are re-parented in place. Sandusky is the subtle case: it is under
Bellhaven in the CRM but gone from the website, and the same address exists under Millstone Health
Partners. It has revenue + AR, so it keeps its record and parent and gets `chow_current_account` pointing
at the existing Millstone account.

Bellhaven accounts missing from the website with no evidence of a new owner (Alliance, Coldwater) are set
to `Needs Review` with a note, not re-parented. Absence from a website doesn't tell us who the owner is.

**Re-run safety.** Every proposal has an idempotency key (hash of kind + account + target values). Decided
keys are never re-queued. Approved changes are visible in the CRM, so they stop being generated, and
accounts marked duplicate or CHOW count as resolved. Writes have a preflight check (the fields must still
hold the values the reviewer saw), guarded creates, and post-write verification. A short or broken scrape
aborts the run rather than flagging half the portfolio. An end-to-end test approves all 31 proposals
against a fake CRM and asserts the next run proposes nothing.

## How I used AI tools

I used Claude Code as the main implementer and kept myself in the role of directing it and checking its
work:

- It explored the site and API first and found the homepage-only community and the 34-vs-35 count before
  any code was written.
- Before writing the matcher, it worked out the expected outcome for every location and every
  Bellhaven-family account by hand. That ground truth became `tests/test_matcher.py`, so the matcher is
  checked against an independent answer rather than its own output.
- Testing used a fake CRM seeded from a snapshot, so no exploratory writes touched the real sandbox. The
  first real write is my own first approval.
- Claude Code then ran the pipeline against the real sandbox and, at my direction, applied 29 of the 31
  proposals through the same executor the review app uses. It did the first PATCH, the first create and
  the first CHOW one at a time and inspected each before batching the rest. It then re-ran the pipeline to
  confirm nothing was re-proposed and audited the end state directly from the CRM (`docs/RUN_LOG.md`).
  I held back two proposals, which I approve and reject on camera in the demo.
- _TODO: add which judgement calls you checked yourself (Kettering survivor, Sandusky, cosmetic renames,
  PO-box street) and anything you would have decided differently._

## What I'd build next

- Re-home contacts from duplicates to the survivor as part of the duplicate proposal.
- Represent acquisitions in the hierarchy (Harborview and Cedar Trail parents now have no current facilities).
- Generalize to every parent company with a per-operator scraper config, plus a shared Postgres ledger
  behind a hosted review app with SSO.
- Alert on aborted runs, send a weekly decision digest, and add batch-approve for kinds reviewers come to trust.
- Propose phone-number corrections. Phone mismatches are shown as evidence and used to pick survivors today,
  but never proposed as changes.

## Time spent

_TODO: fill in honestly._
