"""Snowball: daily runner + dashboard API for stock_scores_v2.py."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output_screener"
HISTORY_DIR = OUTPUT_DIR / "history"
SCREENS_DIR = OUTPUT_DIR / "screens"
FRONTEND_DIST = ROOT / "frontend" / "dist"
