"""Compare stock scores between two days' runs of stock_scores_v2.py.

stock_scores_v2.py archives a dated snapshot (name/sector/score per stock
code) to output_screener/history/scores_<YYYY-MM-DD>.json every time it
runs. This script diffs two of those snapshots and reports, per stock, how
its score moved between the two dates.

Usage:
    python compare_daily_scores.py                        # latest two available dates
    python compare_daily_scores.py --date1 2026-09-04 --date2 2026-09-05
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

HISTORY_DIR = Path("output_screener") / "history"
OUTPUT_DIR = Path("output_screener")


def _available_dates(history_dir: Path = HISTORY_DIR) -> list[str]:
    dates = []
    for path in history_dir.glob("scores_*.json"):
        date = path.stem.removeprefix("scores_")
        dates.append(date)
    return sorted(dates)


def _load_snapshot(date: str, history_dir: Path = HISTORY_DIR) -> dict[str, Any]:
    path = history_dir / f"scores_{date}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"No snapshot for {date} at {path}. Available dates: {_available_dates(history_dir) or '(none yet)'}"
        )
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_score_diff(snapshot1: dict[str, Any], snapshot2: dict[str, Any]) -> list[dict[str, Any]]:
    """Row per stock code seen in either snapshot: name, sector, both scores,
    the diff (date2 - date1), and whether it's new/dropped/common between
    the two dates."""
    stocks1 = snapshot1["stocks"]
    stocks2 = snapshot2["stocks"]
    all_codes = set(stocks1) | set(stocks2)

    rows = []
    for code in all_codes:
        entry1 = stocks1.get(code)
        entry2 = stocks2.get(code)

        if entry1 and entry2:
            status = "common"
            score1, score2 = entry1["score"], entry2["score"]
            name = entry2["name"]
            sector = entry2.get("sector", "")
        elif entry2:
            status = "new"
            score1, score2 = None, entry2["score"]
            name = entry2["name"]
            sector = entry2.get("sector", "")
        else:
            status = "dropped"
            score1, score2 = entry1["score"], None
            name = entry1["name"]
            sector = entry1.get("sector", "")

        diff = round(score2 - score1, 2) if score1 is not None and score2 is not None else None

        rows.append(
            {
                "code": code,
                "name": name,
                "sector": sector,
                "date1": snapshot1["date"],
                "date2": snapshot2["date"],
                "score_date1": score1,
                "score_date2": score2,
                "diff": diff,
                "status": status,
            }
        )

    # Biggest movers first (new/dropped stocks — no diff — sort last within their group)
    rows.sort(key=lambda r: (r["diff"] is None, -abs(r["diff"]) if r["diff"] is not None else 0, r["name"]))
    return rows


def write_diff_csv(rows: list[dict[str, Any]], csv_path: Path) -> None:
    import csv

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["code", "name", "sector", "date1", "date2", "score_date1", "score_date2", "diff", "status"],
        )
        writer.writeheader()
        writer.writerows(rows)


def write_diff_xlsx(rows: list[dict[str, Any]], xlsx_path: Path) -> None:
    import openpyxl
    import pandas as pd
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    df = pd.DataFrame(
        rows, columns=["code", "name", "sector", "date1", "date2", "score_date1", "score_date2", "diff", "status"]
    )

    sheet_name = "Score Diff"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    sheet = workbook[sheet_name]

    for cell in sheet[1]:
        cell.font = Font(name="Arial", bold=True)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = Font(name="Arial")

    for i, col in enumerate(df.columns, start=1):
        max_len = len(str(col))
        for row in sheet.iter_rows(min_row=2, min_col=i, max_col=i):
            value = row[0].value
            if value is not None:
                max_len = max(max_len, len(str(value)))
        sheet.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 40)

    sheet.freeze_panes = "A2"
    workbook.save(xlsx_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Diff two days' stock scores from stock_scores_v2.py history snapshots.")
    parser.add_argument("--date1", help="Earlier date, YYYY-MM-DD (default: 2nd-most-recent available snapshot)")
    parser.add_argument("--date2", help="Later date, YYYY-MM-DD (default: most-recent available snapshot)")
    args = parser.parse_args()

    dates = _available_dates()
    if args.date1 and args.date2:
        date1, date2 = args.date1, args.date2
    else:
        if len(dates) < 2:
            raise SystemExit(
                f"Need at least 2 dated snapshots in {HISTORY_DIR} to compare, found {len(dates)}: {dates}. "
                "Run stock_scores_v2.py on two different days first, or pass --date1/--date2 explicitly."
            )
        date1, date2 = dates[-2], dates[-1]

    print(f"Comparing {date1} -> {date2}")
    snapshot1 = _load_snapshot(date1)
    snapshot2 = _load_snapshot(date2)

    rows = build_score_diff(snapshot1, snapshot2)

    csv_path = OUTPUT_DIR / f"score_diff_{date1}_vs_{date2}.csv"
    write_diff_csv(rows, csv_path)

    xlsx_path = OUTPUT_DIR / f"score_diff_{date1}_vs_{date2}.xlsx"
    write_diff_xlsx(rows, xlsx_path)

    movers = [r for r in rows if r["status"] == "common" and r["diff"]]
    gainers = sorted((r for r in movers if r["diff"] > 0), key=lambda r: -r["diff"])[:5]
    losers = sorted((r for r in movers if r["diff"] < 0), key=lambda r: r["diff"])[:5]
    new_stocks = [r for r in rows if r["status"] == "new"]
    dropped_stocks = [r for r in rows if r["status"] == "dropped"]

    print(f"\n[done] {len(rows)} stocks compared ({len(movers)} with a score change, "
          f"{len(new_stocks)} new, {len(dropped_stocks)} dropped)")
    if gainers:
        print("Top gainers: " + ", ".join(f"{r['name']} (+{r['diff']})" for r in gainers))
    if losers:
        print("Top losers:  " + ", ".join(f"{r['name']} ({r['diff']})" for r in losers))
    print(f"[done] diff CSV  -> {csv_path}")
    print(f"[done] diff XLSX -> {xlsx_path}")
