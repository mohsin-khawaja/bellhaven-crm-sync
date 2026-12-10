## Matching approach

A facility's identity is its **street address, not its name**, since names change when ownership does.
Addresses are normalized and compared within a zip or city; a name decides only when the CRM lacks a usable
street, so same-name look-alikes elsewhere are rejected. At a shared address, a fixed ranking keeps one
survivor and marks the rest duplicates. Crawling every page, not just the directory, found a 35th community.
Per the billing SOP, accounts with revenue and open AR are never re-parented; `chow_current_account` links
them to the new owner. Idempotency keys keep daily re-runs from re-queuing decided changes.

## How I used AI tools

Claude Code wrote most of the code; I directed it and checked its work. Before writing the matcher, it derived
the expected result for every location by hand; that ground truth became tests run on a fake CRM. At my
direction it applied 29 of 31 proposals to the real sandbox, checking the first update, create and CHOW one at
a time, then re-ran to confirm nothing came back. Later it added queue triage and a UI redesign; I saved two
proposals for the demo.

## What I'd build next

- Move contacts off duplicates; show acquisitions in the parent hierarchy.
- Run it for every operator, with a shared ledger behind a hosted app with SSO.
- Alerts on aborted runs, phone-number fixes, triage tuned by past decisions.
