from __future__ import annotations

import argparse
import csv
import datetime
import itertools
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from screener_common import BASE_URL, DEFAULT_TIMEOUT_SECONDS, build_session, clean_text, get_with_retry, is_blocked_page

# ---------------------------------------------------------------------------
# SCREEN_URLS
#
# Merged from two sources:
#   1) The screens that were already hardcoded here.
#   2) Every screen link found in your "Your screens" page (explore/ page
#      source you pasted).
#
# De-duplication is done on the numeric screen ID in the URL (the part right
# after /screens/), NOT the text slug — screener.in sometimes shows a
# different slug for the same screen ID (e.g. "fdfg" vs "s1_fdfg_f" both
# point at /screens/2567387/...), so comparing slugs would miss duplicates.
# Where an ID appeared in both sources, the version already in this file was
# kept and the "new" duplicate was dropped.
#
# NOTE: the two /people/... URLs are shareholder pages, not screens. They
# still get walked the same way (screener.in paginates them identically and
# they link out to /company/<code>/ pages too), but they're not part of the
# "screen vs screen" pairwise comparison below unless you want them to be.
# ---------------------------------------------------------------------------
SCREEN_URLS = [
    # --- already present before ---

    "https://www.screener.in/screens/468181/good-going/",
    "https://www.screener.in/screens/484988/1undervalued-stocks/",
    "https://www.screener.in/screens/485001/3unique-factors/",
    "https://www.screener.in/screens/2464255/anunay-new/",
    "https://www.screener.in/screens/59/magic-formula/",
    "https://www.screener.in/screens/5772/fcf-yield/",
    "https://www.screener.in/screens/6994/low-on-10-year-average-earnings/",
     "https://www.screener.in/screens/3936911/s1_quaterly_pic/",
     "https://www.screener.in/screens/3936911/quaterly_pic_prem/",
     "https://www.screener.in/screens/4080104/cheaper_than_usual_prem/",
    # --- new, pulled from the "Your screens" page source, IDs not seen above ---
    "https://www.screener.in/screens/3936758/s1_book_value_f/",
    "https://www.screener.in/screens/3936741/s1_underated_f/",
    "https://www.screener.in/screens/3936438/s1_high-margin-moat-businesses_f/",
    "https://www.screener.in/screens/3936433/s1_fii_intrest_p/",
    "https://www.screener.in/screens/3936429/s1_promoter-conviction_f/",
    "https://www.screener.in/screens/4080132/promoter_holding_prem/",
    "https://www.screener.in/screens/3936427/s1_free-cash-flow-machines_f/",
    "https://www.screener.in/screens/3936423/s1_garp-growh_trajectory_f/",
    "https://www.screener.in/screens/3934654/s1_quarterly-turnaround_p/",
    "https://www.screener.in/screens/3934648/s1_cheaper-than-usual-and-going-ok_f/",
    "https://www.screener.in/screens/3934646/s1_quality-compounders_roe_p/",
    "https://www.screener.in/screens/460290/high-book-value/",
    "https://www.screener.in/screens/4076388/rsi_l1/",
    "https://www.screener.in/screens/4076382/rsi_l3/",
    "https://www.screener.in/screens/3936932/moving_average_l1/",
    "https://www.screener.in/screens/4076372/moving_average_l2/",
    "https://www.screener.in/screens/4076376/moving_average_l3/",
    "https://www.screener.in/screens/4080148/quaterly_results_prem/"

    # --- shareholder pages (not screens, kept from the original list) ---
    # "https://www.screener.in/people/1627/jhunjhunwala-rekha-rakesh/",
    # "https://www.screener.in/people/127829/mukul-mahavir-agrawal/",
]

def _screen_id(url: str) -> str:
    """Pull the numeric (or otherwise) ID segment out of a screener.in URL,
    e.g. '.../screens/2567387/fdfg/' -> '2567387', '.../people/1627/x/' -> '1627'."""
    segments = [s for s in url.rstrip("/").split("/") if s]
    # segments look like [..., 'screens'|'people', '<id>', '<slug>']
    for i, seg in enumerate(segments):
        if seg in ("screens", "people") and i + 1 < len(segments):
            return segments[i + 1]
    return url  # fallback, shouldn't happen


def dedupe_screen_urls(urls: list[str]) -> list[str]:
    """Keep first occurrence per unique ID, drop the rest, preserve order."""
    seen: set[str] = set()
    result: list[str] = []
    for url in urls:
        sid = _screen_id(url)
        if sid in seen:
            continue
        seen.add(sid)
        result.append(url)
    return result


SCREEN_URLS = dedupe_screen_urls(SCREEN_URLS)


# ---------------------------------------------------------------------------
# SCREEN_WEIGHTS
#
# How much each screen's presence counts toward a stock's score. Every screen
# defaults to a weight of DEFAULT_SCREEN_WEIGHT (1.0 = all screens treated
# equally, same behaviour as before). To make a screen count more or less,
# add its ID here — the easiest way to find the ID is to look at the number
# right after /screens/ in its URL (e.g. for
# ".../screens/3936758/s1_book_value_f/" the ID is "3936758").
#
# Example — make "Magic Formula" (id 59) count double, and "fraud" (id
# 3092936) count for half:
#     SCREEN_WEIGHTS = {
#         "59": 2.0,
#         "3092936": 0.5,
#     }
# ---------------------------------------------------------------------------
DEFAULT_SCREEN_WEIGHT = 1.0

SCREEN_WEIGHTS: dict[str, float] = {
    # "<screen_id>": <weight>,   <- add overrides here, anything not listed uses DEFAULT_SCREEN_WEIGHT
    "59": 1.5,
    "460257":1.2,
    "985942":1.5,
    "485001":0.6,
    "468181":0.6,
    "3936932":1.6,
    "4076372":1.4,
    "4076388":1.5
}


def get_screen_weight(screen_url: str, weights: dict[str, float] | None = None) -> float:
    """Look up the configured weight for a screen URL, falling back to
    DEFAULT_SCREEN_WEIGHT if it isn't in the override dict."""
    weights = SCREEN_WEIGHTS if weights is None else weights
    return weights.get(_screen_id(screen_url), DEFAULT_SCREEN_WEIGHT)


# Matches links like:
# https://www.screener.in/company/SPARC/                (absolute, seen anonymously)
# /company/SPARC/                                        (relative, seen when logged in)
# https://screener.in/company/SPARC/                      (no www)
COMPANY_LINK_RE = re.compile(r"^(?:https?://(?:www\.)?screener\.in)?/company/(?P<code>[^/]+)/")

PAGE_COUNT_RE = re.compile(r"Showing page \d+ of (?P<total>\d+)", re.IGNORECASE)

OUTPUT_DIR = Path("output_screener")
SCREENS_DIR = OUTPUT_DIR / "screens"
DEBUG_DIR = OUTPUT_DIR / "debug"
HISTORY_DIR = OUTPUT_DIR / "history"

# ---------------------------------------------------------------------------
# SECTOR_MAP_PATH
#
# Path to the sector-to-stocks JSON (e.g. all_sector_stocks.json), which maps
# each sector name to the list of stock names screener.in classifies under
# it. Ships alongside this script by default. Used to figure out which
# sectors your screens actually cover, and how deeply, versus the full
# sector universe. If the file isn't found, sector analysis is skipped with
# a warning — everything else in the script still runs normally.
# ---------------------------------------------------------------------------
SECTOR_MAP_PATH = Path(__file__).resolve().parent / "all_sector_stocks.json"


def _extract_stocks_from_page(soup: BeautifulSoup) -> list[dict[str, str]]:
    seen_codes: set[str] = set()
    stocks: list[dict[str, str]] = []

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        match = COMPANY_LINK_RE.match(href)
        if not match:
            continue

        code = match.group("code")
        if code in seen_codes:
            continue
        seen_codes.add(code)

        name = clean_text(anchor.get_text())
        if not name:
            continue

        stocks.append({"name": name, "code": code, "url": urljoin(BASE_URL, href)})

    return stocks


def _extract_total_pages(soup: BeautifulSoup) -> int:
    text = clean_text(soup.get_text(" "))
    match = PAGE_COUNT_RE.search(text)
    return int(match.group("total")) if match else 1


def fetch_screen_stocks(
    screen_url: str,
    session,
    delay_seconds: float = 1.0,
    results_per_page: int = 50,
) -> dict[str, Any]:
    """Walk every page of one screener.in screen and return its unique
    stocks. Public screens work anonymously; private/unlisted ones need a
    logged-in session (see screener_common.build_session)."""

    base = screen_url.rstrip("/") + "/"
    first_page_url = f"{base}?limit={results_per_page}"

    response = get_with_retry(session, first_page_url, timeout=DEFAULT_TIMEOUT_SECONDS)
    soup = BeautifulSoup(response.text, "lxml")

    if is_blocked_page(soup):
        raise RuntimeError(
            f"{screen_url} is showing a login/paywall prompt, not results — "
            "this screen likely needs an authenticated session. Set SCREENER_EMAIL "
            "and SCREENER_PASSWORD in a .env file and re-run."
        )

    title_el = soup.select_one("h1")
    title = clean_text(title_el.get_text()) if title_el else clean_text(soup.title.get_text() if soup.title else "")

    total_pages = _extract_total_pages(soup)
    page_1_stocks = _extract_stocks_from_page(soup)

    if not page_1_stocks:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        slug = screen_url.rstrip("/").split("/")[-1]
        debug_path = DEBUG_DIR / f"{slug}_page1.html"
        debug_path.write_text(response.text, encoding="utf-8")
        print(
            f"    ! page 1 of {screen_url} had 0 stock links even though it wasn't "
            f"flagged as a login/paywall page — raw HTML saved to {debug_path} for inspection"
        )

    all_stocks: dict[str, dict[str, str]] = {s["code"]: s for s in page_1_stocks}

    for page in range(2, total_pages + 1):
        time.sleep(delay_seconds)
        page_url = f"{base}?limit={results_per_page}&page={page}"
        page_response = get_with_retry(session, page_url, timeout=DEFAULT_TIMEOUT_SECONDS)
        page_soup = BeautifulSoup(page_response.text, "lxml")
        if is_blocked_page(page_soup):
            print(f"    ! page {page} of {screen_url} was blocked mid-pagination, stopping here")
            break
        for stock in _extract_stocks_from_page(page_soup):
            all_stocks.setdefault(stock["code"], stock)

    stocks = list(all_stocks.values())
    return {
        "screenUrl": screen_url,
        "screenTitle": title,
        "totalPages": total_pages,
        "stockCount": len(stocks),
        "stocks": stocks,
    }


def _slug_from_screen_url(screen_url: str) -> str:
    segments = [segment for segment in screen_url.rstrip("/").split("/") if segment]
    return segments[-1] if segments else "screen"


def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def build_snapshot(
    result: dict[str, Any],
    per_screen_results: list[dict[str, Any]],
    failed_urls: list[str] | None = None,
    run_date: str | None = None,
) -> dict[str, Any]:
    """Build a v2 snapshot: the original date/stocks{code:{name,sector,score}}
    shape (so compare_daily_scores.py keeps working) plus, per stock, which
    screens it was in, and run-level screen metadata (weights, stock counts,
    failures). That extra detail is what lets Snowball explain WHY a score
    moved between two runs."""
    run_date = run_date or datetime.date.today().isoformat()
    screens = [
        {
            "id": _screen_id(sd["screenUrl"]),
            "title": sd["screenTitle"] or sd["screenUrl"],
            "url": sd["screenUrl"],
            "weight": get_screen_weight(sd["screenUrl"]),
            "stockCount": sd["stockCount"],
            "status": "ok",
        }
        for sd in per_screen_results
    ]
    for url in failed_urls or []:
        screens.append(
            {"id": _screen_id(url), "title": _slug_from_screen_url(url), "url": url,
             "weight": get_screen_weight(url), "stockCount": 0, "status": "failed"}
        )
    return {
        "schemaVersion": 2,
        "date": run_date,
        "generatedAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "totalWeight": result["totalWeight"],
        "screens": screens,
        "stocks": {
            s["code"]: {
                "name": s["name"],
                "sector": s.get("sector", ""),
                "score": s["score"],
                "screens": s.get("screenIds", []),
                "appearances": s["appearances"],
                "weightedAppearances": s["weightedAppearances"],
            }
            for s in result["stocks"]
        },
    }


def write_history_snapshot(
    result: dict[str, Any],
    per_screen_results: list[dict[str, Any]] | None = None,
    failed_urls: list[str] | None = None,
    history_dir: Path = HISTORY_DIR,
    run_date: str | None = None,
) -> Path:
    """Archive today's snapshot under history/scores_<YYYY-MM-DD>.json (see
    build_snapshot). Re-running on the same date overwrites that date's
    snapshot rather than creating a duplicate, so this is safe to run
    multiple times a day — compare_daily_scores.py always just diffs
    whichever two dated snapshots you point it at."""
    snapshot = build_snapshot(result, per_screen_results or [], failed_urls, run_date)
    run_date = snapshot["date"]
    snapshot_path = history_dir / f"scores_{run_date}.json"
    _save_json(snapshot_path, snapshot)
    return snapshot_path


def _load_json_if_exists(path: Path) -> Any | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def fetch_all_screens(
    screen_urls: list[str] = SCREEN_URLS,
    delay_seconds: float = 1.0,
    refresh: bool = False,
    failures: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch (or load cached) stock lists for every screen URL, in order.
    URLs that fail to fetch are appended to `failures` (if given) so callers
    can record which screens were missing from a run."""
    session = build_session()
    per_screen_results: list[dict[str, Any]] = []

    for i, screen_url in enumerate(screen_urls, start=1):
        slug = _slug_from_screen_url(screen_url)
        screen_path = SCREENS_DIR / f"{slug}_output.json"
        print(f"[{i}/{len(screen_urls)}] {screen_url}")

        screen_data = None if refresh else _load_json_if_exists(screen_path)
        if screen_data is None:
            try:
                screen_data = fetch_screen_stocks(screen_url, session, delay_seconds=delay_seconds)
            except Exception as error:  # noqa: BLE001 - keep going on a single screen's failure
                print(f"    ! failed to fetch {screen_url}: {error}")
                if failures is not None:
                    failures.append(screen_url)
                continue
            _save_json(screen_path, screen_data)
            time.sleep(delay_seconds)
        else:
            print(f"    reusing cached {screen_path}")

        per_screen_results.append(screen_data)

    return per_screen_results


def build_stock_scores(per_screen_results: list[dict[str, Any]], weights: dict[str, float] | None = None) -> dict[str, Any]:
    """Score stocks by weighted screen presence. Every screen contributes its
    configured weight (default 1.0, see SCREEN_WEIGHTS) toward each of its
    stocks; a stock's score is its total weight-of-appearance normalized out
    of the total weight of all screens fetched. With every weight left at
    the default 1.0 this reduces exactly to the old "% of screens it's in"
    behaviour."""
    weights = SCREEN_WEIGHTS if weights is None else weights

    appearances: dict[str, dict[str, Any]] = {}  # code -> {name, code, url, count, weightedCount, screens: [titles]}
    total_weight = 0.0

    for screen_data in per_screen_results:
        screen_weight = get_screen_weight(screen_data["screenUrl"], weights)
        total_weight += screen_weight

        for stock in screen_data["stocks"]:
            code = stock["code"]
            if code not in appearances:
                appearances[code] = {
                    "name": stock["name"],
                    "code": code,
                    "url": stock["url"],
                    "count": 0,
                    "weightedCount": 0.0,
                    "screens": [],
                    "screenIds": [],
                }
            appearances[code]["count"] += 1
            appearances[code]["weightedCount"] += screen_weight
            appearances[code]["screens"].append(screen_data["screenTitle"] or screen_data["screenUrl"])
            appearances[code]["screenIds"].append(_screen_id(screen_data["screenUrl"]))

    total_screens = len(per_screen_results)
    scored_stocks = []
    for entry in appearances.values():
        normalized_score = round((entry["weightedCount"] / total_weight) * 100, 2) if total_weight else 0.0
        scored_stocks.append(
            {
                "name": entry["name"],
                "code": entry["code"],
                "url": entry["url"],
                "appearances": entry["count"],
                "totalScreens": total_screens,
                "weightedAppearances": round(entry["weightedCount"], 4),
                "totalWeight": round(total_weight, 4),
                "score": normalized_score,
                "screens": entry["screens"],
                "screenIds": entry["screenIds"],
            }
        )

    scored_stocks.sort(key=lambda s: (-s["score"], s["name"]))

    return {
        "screenCount": total_screens,
        "totalWeight": round(total_weight, 4),
        "uniqueStockCount": len(scored_stocks),
        "stocks": scored_stocks,
    }


# Stocks that appear in fewer than this many screens are dropped from the
# scored outputs. Default 1 = keep every stock (the Snowball website has a
# "min screens" filter instead). Use --min-screens 3 to drop stocks found in
# only 1 or 2 screens from the files.
MIN_SCREEN_APPEARANCES = 1


def drop_low_appearance_stocks(result: dict[str, Any], min_appearances: int = MIN_SCREEN_APPEARANCES) -> int:
    """Remove stocks found in fewer than `min_appearances` screens from
    `result` in place (and refresh uniqueStockCount). Scores are untouched:
    they were already normalized against all screens. Returns how many
    stocks were removed."""
    before = len(result["stocks"])
    result["stocks"] = [s for s in result["stocks"] if s["appearances"] >= min_appearances]
    result["uniqueStockCount"] = len(result["stocks"])
    return before - len(result["stocks"])


# ---------------------------------------------------------------------------
# Round-robin pairwise comparison
#
# For every distinct pair of screens (screen 1 vs screen 2, screen 1 vs
# screen 3, ... screen N-1 vs screen N — i.e. every combination, each pair
# counted once) this computes how many stocks the two screens have in
# common, plus the actual overlapping stock codes/names.
# ---------------------------------------------------------------------------
def build_pairwise_common_stocks(per_screen_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # code -> name, so we can print names alongside codes in the overlap list
    code_to_name: dict[str, str] = {}
    screen_stock_sets: list[tuple[str, str, set[str]]] = []  # (title, url, set-of-codes)

    for screen_data in per_screen_results:
        codes = set()
        for stock in screen_data["stocks"]:
            codes.add(stock["code"])
            code_to_name.setdefault(stock["code"], stock["name"])
        title = screen_data["screenTitle"] or screen_data["screenUrl"]
        screen_stock_sets.append((title, screen_data["screenUrl"], codes))

    pairwise: list[dict[str, Any]] = []
    for (title_a, url_a, codes_a), (title_b, url_b, codes_b) in itertools.combinations(screen_stock_sets, 2):
        common_codes = sorted(codes_a & codes_b)
        pairwise.append(
            {
                "screenA": title_a,
                "screenAUrl": url_a,
                "screenB": title_b,
                "screenBUrl": url_b,
                "commonCount": len(common_codes),
                "commonStocks": [{"code": c, "name": code_to_name.get(c, c)} for c in common_codes],
            }
        )

    # Most-overlapping pairs first
    pairwise.sort(key=lambda p: -p["commonCount"])
    return pairwise


def write_pairwise_common_csv(pairwise: list[dict[str, Any]], csv_path: Path) -> None:
    """Flat 'screen A vs screen B -> N common stocks' list, one row per pair."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["screenA", "screenB", "commonCount", "commonStockCodes"])
        writer.writeheader()
        for pair in pairwise:
            writer.writerow(
                {
                    "screenA": pair["screenA"],
                    "screenB": pair["screenB"],
                    "commonCount": pair["commonCount"],
                    "commonStockCodes": "; ".join(s["code"] for s in pair["commonStocks"]),
                }
            )


def _style_xlsx_sheet(sheet, df) -> None:
    """Shared formatting: bold Arial header, plain Arial body, auto-sized columns."""
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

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
        sheet.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 60)


def write_pairwise_common_xlsx(pairwise: list[dict[str, Any]], xlsx_path: Path) -> None:
    """Same data as write_pairwise_common_csv, as a formatted .xlsx workbook."""
    import openpyxl
    import pandas as pd

    rows = [
        {
            "screenA": pair["screenA"],
            "screenB": pair["screenB"],
            "commonCount": pair["commonCount"],
            "commonStockCodes": "; ".join(s["code"] for s in pair["commonStocks"]),
            "commonStockNames": "; ".join(s["name"] for s in pair["commonStocks"]),
        }
        for pair in pairwise
    ]
    df = pd.DataFrame(rows, columns=["screenA", "screenB", "commonCount", "commonStockCodes", "commonStockNames"])

    sheet_name = "Pairwise Common Stocks"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    _style_xlsx_sheet(workbook[sheet_name], df)
    # freeze header row + first two columns (screenA/screenB) so long lists stay readable
    workbook[sheet_name].freeze_panes = "C2"
    workbook.save(xlsx_path)


def _build_common_matrix_rows(per_screen_results: list[dict[str, Any]], pairwise: list[dict[str, Any]]):
    """Shared matrix-building logic used by both the CSV and xlsx writers."""
    titles = [sd["screenTitle"] or sd["screenUrl"] for sd in per_screen_results]

    common_lookup: dict[frozenset, int] = {}
    for pair in pairwise:
        key = frozenset({pair["screenA"], pair["screenB"]})
        common_lookup[key] = pair["commonCount"]

    stock_count_lookup = {(sd["screenTitle"] or sd["screenUrl"]): sd["stockCount"] for sd in per_screen_results}

    matrix_rows = []
    for row_title in titles:
        row = [row_title]
        for col_title in titles:
            if row_title == col_title:
                row.append(stock_count_lookup.get(row_title, ""))
            else:
                row.append(common_lookup.get(frozenset({row_title, col_title}), 0))
        matrix_rows.append(row)

    return titles, matrix_rows


def write_pairwise_common_matrix_csv(per_screen_results: list[dict[str, Any]], pairwise: list[dict[str, Any]], csv_path: Path) -> None:
    """Square N x N matrix: rows/cols = screen titles, cell = common stock
    count between that row/col pair (diagonal = stock count of that screen
    itself)."""
    titles, matrix_rows = _build_common_matrix_rows(per_screen_results, pairwise)

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([""] + titles)
        for row in matrix_rows:
            writer.writerow(row)


def write_pairwise_common_matrix_xlsx(per_screen_results: list[dict[str, Any]], pairwise: list[dict[str, Any]], xlsx_path: Path) -> None:
    """Same N x N matrix as write_pairwise_common_matrix_csv, as a formatted
    .xlsx workbook. Diagonal cells (a screen vs itself) are shaded to make
    the grid easier to scan."""
    import openpyxl
    import pandas as pd
    from openpyxl.styles import Font, PatternFill

    titles, matrix_rows = _build_common_matrix_rows(per_screen_results, pairwise)
    df = pd.DataFrame([row[1:] for row in matrix_rows], index=titles, columns=titles)

    sheet_name = "Common Stocks Matrix"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=True, index_label="")

    workbook = openpyxl.load_workbook(xlsx_path)
    sheet = workbook[sheet_name]

    header_font = Font(name="Arial", bold=True)
    body_font = Font(name="Arial")
    diagonal_fill = PatternFill(start_color="FFEFEFEF", end_color="FFEFEFEF", fill_type="solid")

    for cell in sheet[1]:
        cell.font = header_font
    for row_idx, row in enumerate(sheet.iter_rows(min_row=2), start=2):
        for col_idx, cell in enumerate(row, start=1):
            cell.font = header_font if col_idx == 1 else body_font
            if col_idx > 1 and row_idx == col_idx:  # diagonal: screen vs itself
                cell.fill = diagonal_fill

    from openpyxl.utils import get_column_letter

    for i in range(1, len(titles) + 2):
        max_len = max(
            (len(str(sheet.cell(row=r, column=i).value)) for r in range(1, sheet.max_row + 1) if sheet.cell(row=r, column=i).value is not None),
            default=8,
        )
        sheet.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 40)

    sheet.freeze_panes = "B2"
    workbook.save(xlsx_path)


def build_unique_stocks_per_screen(result: dict[str, Any], per_screen_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """For each screen, find the stocks that appear in that screen and in NO
    other screen (appearances == 1 in the overall build_stock_scores result).
    Relies on 'result' from build_stock_scores(), which already tracked, per
    stock, exactly which screen title(s) it showed up in."""

    # title -> list of stocks that are unique to that screen
    unique_by_title: dict[str, list[dict[str, Any]]] = {}
    for stock in result["stocks"]:
        if stock["appearances"] == 1:
            title = stock["screens"][0]
            unique_by_title.setdefault(title, []).append(stock)

    rows: list[dict[str, Any]] = []
    for screen_data in per_screen_results:
        title = screen_data["screenTitle"] or screen_data["screenUrl"]
        unique_stocks = sorted(unique_by_title.get(title, []), key=lambda s: s["name"])
        rows.append(
            {
                "screenTitle": title,
                "screenUrl": screen_data["screenUrl"],
                "screenWeight": get_screen_weight(screen_data["screenUrl"]),
                "totalStockCount": screen_data["stockCount"],
                "uniqueStockCount": len(unique_stocks),
                "uniqueStocks": [{"code": s["code"], "name": s["name"]} for s in unique_stocks],
            }
        )

    # Most unique first
    rows.sort(key=lambda r: -r["uniqueStockCount"])
    return rows


def write_unique_stocks_per_screen_csv(rows: list[dict[str, Any]], csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["screenTitle", "screenUrl", "screenWeight", "totalStockCount", "uniqueStockCount", "uniqueStockCodes", "uniqueStockNames"],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "screenTitle": row["screenTitle"],
                    "screenUrl": row["screenUrl"],
                    "screenWeight": row["screenWeight"],
                    "totalStockCount": row["totalStockCount"],
                    "uniqueStockCount": row["uniqueStockCount"],
                    "uniqueStockCodes": "; ".join(s["code"] for s in row["uniqueStocks"]),
                    "uniqueStockNames": "; ".join(s["name"] for s in row["uniqueStocks"]),
                }
            )


def write_unique_stocks_per_screen_xlsx(rows: list[dict[str, Any]], xlsx_path: Path) -> None:
    import openpyxl
    import pandas as pd

    df = pd.DataFrame(
        [
            {
                "screenTitle": row["screenTitle"],
                "screenUrl": row["screenUrl"],
                "screenWeight": row["screenWeight"],
                "totalStockCount": row["totalStockCount"],
                "uniqueStockCount": row["uniqueStockCount"],
                "uniqueStockCodes": "; ".join(s["code"] for s in row["uniqueStocks"]),
                "uniqueStockNames": "; ".join(s["name"] for s in row["uniqueStocks"]),
            }
            for row in rows
        ],
        columns=["screenTitle", "screenUrl", "screenWeight", "totalStockCount", "uniqueStockCount", "uniqueStockCodes", "uniqueStockNames"],
    )

    sheet_name = "Unique Stocks Per Screen"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    _style_xlsx_sheet(workbook[sheet_name], df)
    workbook[sheet_name].freeze_panes = "A2"
    workbook.save(xlsx_path)


# ---------------------------------------------------------------------------
# Sector-wise analysis
#
# Uses a sector-to-stocks map (see SECTOR_MAP_PATH) to tag every stock your
# screens pull with its industry sector, then reports which sectors show up
# across your screens, how many of each sector's full universe you're
# actually covering, and (per screen) which sectors it leans toward.
# ---------------------------------------------------------------------------
def _normalize_stock_name(name: str) -> str:
    """Loose matching key: collapse whitespace, lowercase. The sector map and
    screener.in's own company-link text both come from screener.in, so exact
    (case/whitespace-insensitive) matches are the common case; anything left
    unmatched is reported separately rather than guessed at."""
    return re.sub(r"\s+", " ", name.strip()).lower()


def load_sector_universe(json_path: Path = SECTOR_MAP_PATH) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Load a {sector: [stock names]} JSON file and return:
    - name_to_sector: normalized stock name -> sector (first sector wins if a
      name appears in more than one sector's list)
    - sector_universe: sector -> original list of stock names, for computing
      coverage against the full universe screener.in tracks per sector
    """
    with json_path.open("r", encoding="utf-8") as handle:
        raw: dict[str, list[str]] = json.load(handle)

    name_to_sector: dict[str, str] = {}
    for sector, names in raw.items():
        for name in names:
            name_to_sector.setdefault(_normalize_stock_name(name), sector)

    return name_to_sector, raw


def attach_stock_sectors(result: dict[str, Any], name_to_sector: dict[str, str] | None) -> None:
    """Mutates result['stocks'] in place, adding a 'sector' key to every
    stock dict — this is what lets stock_scores_output.json,
    stock_scores_detailed_output.csv/.xlsx, and stock_scores_final_output.csv/.xlsx
    all be filtered/sorted by sector directly. If name_to_sector is None (no
    sector map available) or a stock's name doesn't match anything in the
    map, 'sector' is set to "Unmatched" rather than left blank, so the
    column is always present and filter-friendly either way."""
    for stock in result["stocks"]:
        if name_to_sector is None:
            stock["sector"] = ""
        else:
            stock["sector"] = name_to_sector.get(_normalize_stock_name(stock["name"]), "Unmatched")


def build_sector_analysis(result: dict[str, Any], name_to_sector: dict[str, str], sector_universe: dict[str, list[str]]) -> dict[str, Any]:
    """For every stock found across your screens (result['stocks'] from
    build_stock_scores), tag it with a sector and aggregate: how many of
    each sector's stocks you're covering, out of that sector's full universe,
    plus the top stocks (by score) within each sector."""
    sector_covered_codes: dict[str, set[str]] = {}
    sector_stock_details: dict[str, list[dict[str, Any]]] = {}
    unmatched_stocks: list[dict[str, Any]] = []

    for stock in result["stocks"]:
        sector = name_to_sector.get(_normalize_stock_name(stock["name"]))
        if sector is None:
            unmatched_stocks.append({"name": stock["name"], "code": stock["code"], "score": stock["score"]})
            continue
        sector_covered_codes.setdefault(sector, set()).add(stock["code"])
        sector_stock_details.setdefault(sector, []).append(stock)

    all_sectors = set(sector_universe.keys()) | set(sector_covered_codes.keys())
    sector_rows: list[dict[str, Any]] = []
    for sector in sorted(all_sectors):
        universe_size = len(sector_universe.get(sector, []))
        covered = sector_covered_codes.get(sector, set())
        covered_count = len(covered)
        coverage_pct = round((covered_count / universe_size) * 100, 2) if universe_size else 0.0
        details = sorted(sector_stock_details.get(sector, []), key=lambda s: -s["score"])
        sector_rows.append(
            {
                "sector": sector,
                "universeSize": universe_size,
                "coveredCount": covered_count,
                "coveragePercent": coverage_pct,
                "topStocks": [{"name": s["name"], "code": s["code"], "score": s["score"]} for s in details[:10]],
            }
        )

    sector_rows.sort(key=lambda r: -r["coveredCount"])

    return {
        "totalStocksAnalyzed": len(result["stocks"]),
        "matchedStockCount": len(result["stocks"]) - len(unmatched_stocks),
        "unmatchedStockCount": len(unmatched_stocks),
        "unmatchedStocks": unmatched_stocks,
        "sectors": sector_rows,
    }


def write_sector_analysis_csv(sector_analysis: dict[str, Any], csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["sector", "universeSize", "coveredCount", "coveragePercent", "topStockNames", "topStockCodes"],
        )
        writer.writeheader()
        for row in sector_analysis["sectors"]:
            writer.writerow(
                {
                    "sector": row["sector"],
                    "universeSize": row["universeSize"],
                    "coveredCount": row["coveredCount"],
                    "coveragePercent": row["coveragePercent"],
                    "topStockNames": "; ".join(s["name"] for s in row["topStocks"]),
                    "topStockCodes": "; ".join(s["code"] for s in row["topStocks"]),
                }
            )


def write_sector_analysis_xlsx(sector_analysis: dict[str, Any], xlsx_path: Path) -> None:
    import openpyxl
    import pandas as pd

    df = pd.DataFrame(
        [
            {
                "sector": row["sector"],
                "universeSize": row["universeSize"],
                "coveredCount": row["coveredCount"],
                "coveragePercent": row["coveragePercent"],
                "topStockNames": "; ".join(s["name"] for s in row["topStocks"]),
                "topStockCodes": "; ".join(s["code"] for s in row["topStocks"]),
            }
            for row in sector_analysis["sectors"]
        ],
        columns=["sector", "universeSize", "coveredCount", "coveragePercent", "topStockNames", "topStockCodes"],
    )

    sheet_name = "Sector Analysis"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    _style_xlsx_sheet(workbook[sheet_name], df)
    workbook[sheet_name].freeze_panes = "A2"
    workbook.save(xlsx_path)


def build_screen_sector_breakdown(
    per_screen_results: list[dict[str, Any]], name_to_sector: dict[str, str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Per-screen sector breakdown: for each screen, how many of its stocks
    fall into each sector. Returns (rows, sectors_sorted) where each row is
    {"screenTitle": ..., "<sector>": count, ...} and sectors_sorted is the
    ordered list of sector column names actually seen (only sectors that
    appear in at least one screen are included, to keep the table compact)."""
    all_sectors_seen: set[str] = set()
    per_screen_counts: list[tuple[str, dict[str, int]]] = []

    for screen_data in per_screen_results:
        counts: dict[str, int] = {}
        for stock in screen_data["stocks"]:
            sector = name_to_sector.get(_normalize_stock_name(stock["name"]))
            if sector is None:
                continue
            counts[sector] = counts.get(sector, 0) + 1
            all_sectors_seen.add(sector)
        title = screen_data["screenTitle"] or screen_data["screenUrl"]
        per_screen_counts.append((title, counts))

    sectors_sorted = sorted(all_sectors_seen)
    rows = []
    for title, counts in per_screen_counts:
        row: dict[str, Any] = {"screenTitle": title}
        for sector in sectors_sorted:
            row[sector] = counts.get(sector, 0)
        rows.append(row)

    return rows, sectors_sorted


def write_screen_sector_breakdown_csv(rows: list[dict[str, Any]], sectors_sorted: list[str], csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["screenTitle"] + sectors_sorted)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_screen_sector_breakdown_xlsx(rows: list[dict[str, Any]], sectors_sorted: list[str], xlsx_path: Path) -> None:
    import openpyxl
    import pandas as pd

    df = pd.DataFrame(rows, columns=["screenTitle"] + sectors_sorted)

    sheet_name = "Screen x Sector"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    _style_xlsx_sheet(workbook[sheet_name], df)
    workbook[sheet_name].freeze_panes = "B2"
    workbook.save(xlsx_path)


def write_detailed_workbook(
    result: dict[str, Any],
    xlsx_path: Path,
    sector_analysis: dict[str, Any] | None = None,
    screen_sector_rows: list[dict[str, Any]] | None = None,
    sectors_sorted: list[str] | None = None,
) -> None:
    """Consolidated version of stock_scores_detailed_output: the full
    per-stock detail (name, code, sector, url, appearances, weight, score,
    which screens it came from) on one sheet, PLUS — when sector data is
    available — the sector-level summary and the screen-by-sector breakdown
    as additional tabs in the SAME workbook, so everything sector-related
    lives in one file instead of being scattered across separate ones.
    stock_scores_detailed_output.csv still exists alongside this and stays a
    flat single-sheet file; this .xlsx is the multi-tab version."""
    import openpyxl
    import pandas as pd

    detailed_rows = [
        {
            "name": s["name"],
            "code": s["code"],
            "sector": s.get("sector", ""),
            "url": s["url"],
            "appearances": s["appearances"],
            "totalScreens": s["totalScreens"],
            "weightedAppearances": s.get("weightedAppearances", ""),
            "totalWeight": s.get("totalWeight", ""),
            "score": s["score"],
            "screens": "; ".join(s["screens"]),
            "fraudScore": s.get("fraudScore", ""),
            "growthScore": s.get("growthScore", ""),
            "fraudReason": s.get("fraudReason", ""),
            "growthReason": s.get("growthReason", ""),
        }
        for s in result["stocks"]
    ]
    detailed_df = pd.DataFrame(
        detailed_rows,
        columns=["name", "code", "sector", "url", "appearances", "totalScreens", "weightedAppearances", "totalWeight", "score", "screens", "fraudScore", "growthScore", "fraudReason", "growthReason"],
    )

    sheets: list[tuple[str, Any]] = [("Detailed Stock Scores", detailed_df)]

    if sector_analysis is not None:
        sector_df = pd.DataFrame(
            [
                {
                    "sector": row["sector"],
                    "universeSize": row["universeSize"],
                    "coveredCount": row["coveredCount"],
                    "coveragePercent": row["coveragePercent"],
                    "topStockNames": "; ".join(t["name"] for t in row["topStocks"]),
                    "topStockCodes": "; ".join(t["code"] for t in row["topStocks"]),
                }
                for row in sector_analysis["sectors"]
            ],
            columns=["sector", "universeSize", "coveredCount", "coveragePercent", "topStockNames", "topStockCodes"],
        )
        sheets.append(("Sector Summary", sector_df))

    if screen_sector_rows is not None and sectors_sorted is not None:
        breakdown_df = pd.DataFrame(screen_sector_rows, columns=["screenTitle"] + sectors_sorted)
        sheets.append(("Screen x Sector", breakdown_df))

    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets:
            df.to_excel(writer, index=False, sheet_name=sheet_name)

    workbook = openpyxl.load_workbook(xlsx_path)
    for sheet_name, df in sheets:
        sheet = workbook[sheet_name]
        _style_xlsx_sheet(sheet, df)
        sheet.freeze_panes = "A2"
    workbook.save(xlsx_path)


def write_detailed_csv(result: dict[str, Any], csv_path: Path) -> None:
    """Intermediate output: every stock with its full appearance detail
    (which screens it came from), for clarity/debugging."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["name", "code", "sector", "url", "appearances", "totalScreens", "weightedAppearances", "totalWeight", "score", "screens", "fraudScore", "growthScore", "fraudReason", "growthReason"],
            restval="",
        )
        writer.writeheader()
        for stock in result["stocks"]:
            row = dict(stock)
            row.pop("screenIds", None)  # only used for the history snapshot
            row["screens"] = "; ".join(row["screens"])
            writer.writerow(row)


def write_final_outputs(result: dict[str, Any], csv_path: Path, xlsx_path: Path) -> None:
    """Final deliverable: just stock name + code + score, as CSV and a
    formatted Excel workbook (bold Arial header, auto-sized columns)."""
    import pandas as pd
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    rows = [
        {
            "stock_name": s["name"],
            "code": s["code"],
            "sector": s.get("sector", ""),
            "score": s["score"],
            "fraud_score": s.get("fraudScore", ""),
            "growth_score": s.get("growthScore", ""),
        }
        for s in result["stocks"]
    ]
    df = pd.DataFrame(rows, columns=["stock_name", "code", "sector", "score", "fraud_score", "growth_score"])

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(csv_path, index=False)

    sheet_name = "Stock Scores"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)

    import openpyxl

    workbook = openpyxl.load_workbook(xlsx_path)
    sheet = workbook[sheet_name]

    for cell in sheet[1]:
        cell.font = Font(name="Arial", bold=True)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = Font(name="Arial")

    for i, col in enumerate(df.columns, start=1):
        max_len = len(col)
        for row in sheet.iter_rows(min_row=2, min_col=i, max_col=i):
            value = row[0].value
            if value is not None:
                max_len = max(max_len, len(str(value)))
        sheet.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 40)

    workbook.save(xlsx_path)


def run_pipeline(refresh: bool = True, delay: float = 1.0, min_appearances: int = MIN_SCREEN_APPEARANCES, ai: bool = False) -> dict[str, Any]:
    """Run the full fetch -> score -> write-outputs pipeline and return a short
    summary. Used by both the CLI below and the Snowball app's daily job."""
    print(f"Using {len(SCREEN_URLS)} unique screens (deduped by ID) out of the URLs listed in SCREEN_URLS.")
    if SCREEN_WEIGHTS:
        print(f"Screen weight overrides in effect (default {DEFAULT_SCREEN_WEIGHT}): {SCREEN_WEIGHTS}\n")
    else:
        print(f"No screen weight overrides set — every screen uses the default weight {DEFAULT_SCREEN_WEIGHT}.\n")

    failed_urls: list[str] = []
    per_screen_results = fetch_all_screens(SCREEN_URLS, delay_seconds=delay, refresh=refresh, failures=failed_urls)

    # --- 1) original stock-level scoring across all screens ---
    result = build_stock_scores(per_screen_results)

    # Load the sector map (if present) as early as possible and tag every
    # stock with its sector right on `result`, so the sector column flows
    # into every downstream file (JSON, detailed CSV/XLSX, final CSV/XLSX) —
    # not just the dedicated sector-analysis outputs further down.
    name_to_sector: dict[str, str] | None = None
    sector_universe: dict[str, list[str]] | None = None
    if SECTOR_MAP_PATH.exists():
        name_to_sector, sector_universe = load_sector_universe(SECTOR_MAP_PATH)
    attach_stock_sectors(result, name_to_sector)

    # The unique-to-one-screen report needs the stocks that appear in exactly
    # one screen, so build it from the full list BEFORE low-appearance stocks
    # are removed.
    unique_rows = build_unique_stocks_per_screen(result, per_screen_results)

    if min_appearances > 1:
        removed = drop_low_appearance_stocks(result, min_appearances)
        print(f"[filter] removed {removed} stocks found in fewer than {min_appearances} screens; "
              f"{result['uniqueStockCount']} remain")

    # OPTIONAL AI fraud score (0 = proven fraud history, else 1) and 5-year growth
    # score (0-10, business quality only). Off by default because it costs money:
    # only NEW/stale companies are scored (cached 30 days). With ai=False, scores
    # already in the cache are still attached to the outputs, nothing new is bought.
    # Never allowed to fail the run.
    try:
        import ai_scores

        ai_cache = ai_scores.update_ai_scores(result["stocks"]) if ai else ai_scores.load_cache()
        if not ai:
            print("[ai] AI scoring is off for this run (enable with --ai, or the 'AI scores' option in the app)")
        ai_scores.attach_ai_scores(result, ai_cache)
    except Exception as error:  # noqa: BLE001
        print(f"[ai] skipped - {error}")

    history_path = write_history_snapshot(result, per_screen_results, failed_urls)

    json_path = OUTPUT_DIR / "stock_scores_output.json"
    _save_json(json_path, result)

    detailed_csv_path = OUTPUT_DIR / "stock_scores_detailed_output.csv"
    write_detailed_csv(result, detailed_csv_path)

    final_csv_path = OUTPUT_DIR / "stock_scores_final_output.csv"
    final_xlsx_path = OUTPUT_DIR / "stock_scores_final_output.xlsx"
    write_final_outputs(result, final_csv_path, final_xlsx_path)

    # --- 2) round-robin pairwise common-stock comparison ---
    pairwise = build_pairwise_common_stocks(per_screen_results)

    pairwise_json_path = OUTPUT_DIR / "pairwise_common_stocks_output.json"
    _save_json(pairwise_json_path, pairwise)

    pairwise_csv_path = OUTPUT_DIR / "pairwise_common_stocks_output.csv"
    write_pairwise_common_csv(pairwise, pairwise_csv_path)

    pairwise_xlsx_path = OUTPUT_DIR / "pairwise_common_stocks_output.xlsx"
    write_pairwise_common_xlsx(pairwise, pairwise_xlsx_path)

    matrix_csv_path = OUTPUT_DIR / "pairwise_common_stocks_matrix.csv"
    write_pairwise_common_matrix_csv(per_screen_results, pairwise, matrix_csv_path)

    matrix_xlsx_path = OUTPUT_DIR / "pairwise_common_stocks_matrix.xlsx"
    write_pairwise_common_matrix_xlsx(per_screen_results, pairwise, matrix_xlsx_path)

    # --- 3) unique-to-one-screen stock counts (unique_rows built above, pre-filter) ---
    unique_json_path = OUTPUT_DIR / "unique_stocks_per_screen_output.json"
    _save_json(unique_json_path, unique_rows)

    unique_csv_path = OUTPUT_DIR / "unique_stocks_per_screen_output.csv"
    write_unique_stocks_per_screen_csv(unique_rows, unique_csv_path)

    unique_xlsx_path = OUTPUT_DIR / "unique_stocks_per_screen_output.xlsx"
    write_unique_stocks_per_screen_xlsx(unique_rows, unique_xlsx_path)

    # --- 4) sector-wise analysis (only if the sector map file is available) ---
    # name_to_sector / sector_universe were already loaded right after
    # build_stock_scores() above, so the same data used to tag `result`
    # with a sector column is reused here — no re-reading the JSON file.
    sector_analysis: dict[str, Any] | None = None
    breakdown_rows: list[dict[str, Any]] | None = None
    sectors_sorted: list[str] | None = None

    if name_to_sector is not None and sector_universe is not None:
        sector_analysis = build_sector_analysis(result, name_to_sector, sector_universe)

        sector_json_path = OUTPUT_DIR / "sector_analysis_output.json"
        _save_json(sector_json_path, sector_analysis)

        sector_csv_path = OUTPUT_DIR / "sector_analysis_output.csv"
        write_sector_analysis_csv(sector_analysis, sector_csv_path)

        sector_xlsx_path = OUTPUT_DIR / "sector_analysis_output.xlsx"
        write_sector_analysis_xlsx(sector_analysis, sector_xlsx_path)

        breakdown_rows, sectors_sorted = build_screen_sector_breakdown(per_screen_results, name_to_sector)

        breakdown_csv_path = OUTPUT_DIR / "screen_sector_breakdown.csv"
        write_screen_sector_breakdown_csv(breakdown_rows, sectors_sorted, breakdown_csv_path)

        breakdown_xlsx_path = OUTPUT_DIR / "screen_sector_breakdown.xlsx"
        write_screen_sector_breakdown_xlsx(breakdown_rows, sectors_sorted, breakdown_xlsx_path)

        top_sectors = ", ".join(f"{r['sector']} ({r['coveredCount']})" for r in sector_analysis["sectors"][:5])
        print(f"\n[sector] matched {sector_analysis['matchedStockCount']}/{sector_analysis['totalStocksAnalyzed']} stocks to a sector "
              f"({sector_analysis['unmatchedStockCount']} unmatched)")
        print(f"[sector] top 5 covered sectors: {top_sectors}")
        print(f"[done] sector analysis JSON     -> {sector_json_path}")
        print(f"[done] sector analysis CSV      -> {sector_csv_path}")
        print(f"[done] sector analysis XLSX     -> {sector_xlsx_path}")
        print(f"[done] screen x sector CSV      -> {breakdown_csv_path}")
        print(f"[done] screen x sector XLSX     -> {breakdown_xlsx_path}")
    else:
        print(f"\n[sector] skipped — sector map not found at {SECTOR_MAP_PATH} "
              f"(place all_sector_stocks.json next to this script to enable sector analysis; "
              f"'sector' columns elsewhere will just be blank)")

    # --- 5) consolidated multi-sheet workbook: detailed stock list (with
    # sector column) + sector summary + screen-by-sector breakdown, all as
    # tabs in one file ---
    detailed_workbook_path = OUTPUT_DIR / "stock_scores_detailed_output.xlsx"
    write_detailed_workbook(
        result,
        detailed_workbook_path,
        sector_analysis=sector_analysis,
        screen_sector_rows=breakdown_rows,
        sectors_sorted=sectors_sorted,
    )
    print(f"[done] detailed workbook (multi-sheet) -> {detailed_workbook_path}")

    print(f"\n[done] {result['uniqueStockCount']} unique stocks across {result['screenCount']} screens")
    print(f"[done] daily history snapshot    -> {history_path}  (used by compare_daily_scores.py)")
    print(f"[done] intermediate JSON         -> {json_path}")
    print(f"[done] intermediate detailed CSV -> {detailed_csv_path}")
    print(f"[done] FINAL CSV                 -> {final_csv_path}")
    print(f"[done] FINAL XLSX                -> {final_xlsx_path}")
    print(f"[done] pairwise common JSON      -> {pairwise_json_path}")
    print(f"[done] pairwise common CSV       -> {pairwise_csv_path}  (screen A vs screen B -> N common stocks)")
    print(f"[done] pairwise common XLSX      -> {pairwise_xlsx_path}")
    print(f"[done] pairwise common matrix CSV  -> {matrix_csv_path}  (N x N grid of every screen vs every other)")
    print(f"[done] pairwise common matrix XLSX -> {matrix_xlsx_path}")
    print(f"[done] unique-per-screen JSON    -> {unique_json_path}")
    print(f"[done] unique-per-screen CSV     -> {unique_csv_path}  (stocks found ONLY in that screen, no other)")
    print(f"[done] unique-per-screen XLSX    -> {unique_xlsx_path}")

    return {
        "snapshotPath": str(history_path),
        "date": datetime.date.today().isoformat(),
        "uniqueStockCount": result["uniqueStockCount"],
        "screenCount": result["screenCount"],
        "failedScreens": failed_urls,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Score stocks by how many screener.in screens they appear in, "
        "and compare every screen against every other screen (round-robin) for common stocks."
    )
    parser.add_argument("--delay", type=float, default=1.0, help="Base seconds to sleep between page requests")
    parser.add_argument("--use-cache", action="store_true", help="Reuse saved per-screen files in output_screener/screens instead of fetching fresh (default: always fetch fresh)")
    parser.add_argument("--min-screens", type=int, default=MIN_SCREEN_APPEARANCES, help="Drop stocks found in fewer than this many screens (default 1 = keep everything; e.g. 3 removes stocks found in only 1 or 2 screens)")
    parser.add_argument("--ai", action="store_true", help="Also score new/stale companies for fraud history + 5-year growth with OpenAI (needs OPENAI_API_KEY; costs money)")
    args = parser.parse_args()
    run_pipeline(refresh=not args.use_cache, delay=args.delay, min_appearances=args.min_screens, ai=args.ai)
