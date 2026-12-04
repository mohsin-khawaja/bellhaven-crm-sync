"""One daily run: scrape -> read CRM -> match -> merge proposals into the review queue.

The pipeline itself never writes to the CRM; only an approval in the review app does.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass

from .config import Config
from .crm import CRMClient
from .matcher import build_proposals
from .scraper import Fetcher, scrape
from .store import Store

log = logging.getLogger(__name__)


class PipelineAborted(RuntimeError):
    pass


@dataclass
class RunSummary:
    run_id: int
    stats: dict


def resolve_parent_id(cfg: Config, accounts: list[dict]) -> str:
    if cfg.parent_account_id:
        return cfg.parent_account_id
    hits = [a for a in accounts if a["name"].strip().lower() == cfg.parent_account_name.lower()]
    if len(hits) != 1:
        raise PipelineAborted(f"expected exactly one account named {cfg.parent_account_name!r}, found {len(hits)}")
    return hits[0]["account_id"]


def run_pipeline(cfg: Config, store: Store, crm: CRMClient | None = None,
                 fetch: Fetcher | None = None, force: bool = False) -> RunSummary:
    crm = crm or CRMClient(cfg.api_url, cfg.api_token)
    run_id = store.start_run()
    try:
        scraped = scrape(cfg.site_url, fetch)

        # --- guards: a broken scrape must not turn into "everything is off the website" ----
        if not scraped.locations:
            raise PipelineAborted("scrape returned 0 locations")
        if scraped.errors and not force:
            raise PipelineAborted(f"{len(scraped.errors)} page(s) failed to fetch/parse: {scraped.errors[:3]}")
        prev = store.last_ok_run()
        prev_n = (prev or {}).get("stats", {}).get("locations_scraped", 0)
        if prev_n and len(scraped.locations) < prev_n * cfg.min_scrape_ratio and not force:
            raise PipelineAborted(
                f"scraped {len(scraped.locations)} locations vs {prev_n} last run; refusing (use --force)")

        accounts = crm.list_accounts()
        contacts = crm.list_contacts()
        parent_id = resolve_parent_id(cfg, accounts)

        result = build_proposals(scraped.locations, accounts, contacts, parent_id)
        merge = store.upsert_generated(run_id, result.proposals)

        stats = {
            "locations_scraped": len(scraped.locations),
            "directory_claims": scraped.directory_count_claimed,
            "not_in_directory": [l.name for l in scraped.locations if not l.in_directory],
            "crm_accounts": len(accounts),
            "parent_id": parent_id,
            "outcomes": dict(Counter(m.outcome for m in result.matches)),
            "proposals_generated": len(result.proposals),
            "by_kind": dict(Counter(p.kind for p in result.proposals)),
            **merge,
        }
        store.finish_run(run_id, "ok", stats, result.match_summary())
        log.info("run %s ok: %s", run_id, stats)
        return RunSummary(run_id, stats)
    except Exception as exc:
        store.finish_run(run_id, "failed", error=str(exc))
        log.error("run %s failed: %s", run_id, exc)
        raise
