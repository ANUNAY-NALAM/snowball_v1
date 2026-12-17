"""Rebuild a legacy (v1) snapshot as v2 from the cached screens/*.json files.

Only valid when the cached screen files were fetched on the snapshot's date
(otherwise the membership data wouldn't match that day's scores).

    uv run python -m snowball.backfill [YYYY-MM-DD]     # default: latest snapshot
"""

from __future__ import annotations

import datetime
import json
import os
import sys

from . import ROOT, SCREENS_DIR
from .diff import available_dates, is_v2, load_snapshot


def backfill(date: str | None = None) -> str:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    import stock_scores_v2 as ss

    date = date or available_dates()[-1]
    if is_v2(load_snapshot(date)):
        return f"{date}: already v2, nothing to do"

    files = [SCREENS_DIR / f"{ss._slug_from_screen_url(u)}_output.json" for u in ss.SCREEN_URLS]
    existing = [f for f in files if f.exists()]
    if not existing:
        raise SystemExit("No cached screen files to rebuild from.")
    stale = [f.name for f in existing
             if datetime.date.fromtimestamp(f.stat().st_mtime).isoformat() != date]
    if stale:
        raise SystemExit(f"Cached screens weren't fetched on {date}, refusing to backfill: {stale}")

    per_screen = [json.loads(f.read_text(encoding="utf-8")) for f in existing]
    failed = [u for u, f in zip(ss.SCREEN_URLS, files) if not f.exists()]
    result = ss.build_stock_scores(per_screen)
    name_to_sector = ss.load_sector_universe()[0] if ss.SECTOR_MAP_PATH.exists() else None
    ss.attach_stock_sectors(result, name_to_sector)

    # Guard: rebuilt scores must match what was archived that day.
    old = load_snapshot(date)["stocks"]
    mismatched = [s["code"] for s in result["stocks"]
                  if s["code"] in old and abs(old[s["code"]]["score"] - s["score"]) > 0.01]
    if mismatched or len(old) != len(result["stocks"]):
        raise SystemExit(f"Rebuilt scores differ from archived {date} snapshot "
                         f"({len(mismatched)} mismatched, {len(old)} vs {len(result['stocks'])} stocks); not overwriting.")

    ss.write_history_snapshot(result, per_screen, failed, run_date=date)
    return f"{date}: rebuilt as v2 ({len(result['stocks'])} stocks, {len(per_screen)} screens)"


if __name__ == "__main__":
    print(backfill(sys.argv[1] if len(sys.argv) > 1 else None))
