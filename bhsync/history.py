"""Load decisions recorded outside the local ledger (docs/first_run_history.json) into it.

The ledger (data/bhsync.db) is git-ignored, so a fresh clone does not know about decisions made
elsewhere. Importing the first production run's decisions shows them on the Applied tab and lets
re-runs suppress them exactly as if they had been decided on this machine.
"""
from __future__ import annotations

import json
from pathlib import Path

from .store import Store

DEFAULT_HISTORY = Path(__file__).resolve().parent.parent / "docs" / "first_run_history.json"


def import_history(store: Store, path: str | Path = DEFAULT_HISTORY) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return store.import_decided(data["proposals"], decided_at=data["decided_at"],
                                decided_by=data["decided_by"], source=data["source"])
