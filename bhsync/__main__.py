"""CLI: python -m bhsync {run,report,serve,scrape,import-history}"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_config
from .store import Store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bhsync", description="Bellhaven website -> CRM sync")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="scrape + match + queue proposals (never writes to the CRM)")
    p_run.add_argument("--force", action="store_true", help="skip the scrape sanity guards")
    sub.add_parser("report", help="print the review queue")
    p_serve = sub.add_parser("serve", help="start the review app")
    p_serve.add_argument("--port", type=int, default=5050)  # not 5000: macOS AirPlay Receiver owns it
    p_serve.add_argument("--host", default="127.0.0.1")
    sub.add_parser("scrape", help="print scraped locations as JSON")
    p_hist = sub.add_parser("import-history",
                            help="load decisions recorded elsewhere (default: the first production run) into the ledger")
    p_hist.add_argument("path", nargs="?", default=None, help="default: docs/first_run_history.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.cmd == "scrape":
        from .scraper import scrape
        cfg = load_config(require_token=False)
        res = scrape(cfg.site_url)
        print(json.dumps([l.to_dict() for l in res.locations], indent=2))
        return 1 if res.errors else 0

    cfg = load_config(require_token=args.cmd in ("run", "serve"))
    store = Store(cfg.db_path)

    if args.cmd == "run":
        from .pipeline import PipelineAborted, run_pipeline
        try:
            summary = run_pipeline(cfg, store, force=args.force)
        except PipelineAborted as exc:
            print(f"ABORTED: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(summary.stats, indent=2))
        return 0

    if args.cmd == "import-history":
        from .history import DEFAULT_HISTORY, import_history
        print(json.dumps(import_history(store, args.path or DEFAULT_HISTORY)))
        return 0

    if args.cmd == "report":
        for p in store.list():
            print(f"#{p['id']:<4} {p['status']:<9} {p['kind']:<17} {p['confidence']:<6} {p['title']}")
        print(json.dumps(store.counts()))
        return 0

    if args.cmd == "serve":
        from .app import create_app
        create_app(cfg, store).run(host=args.host, port=args.port, debug=False)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
