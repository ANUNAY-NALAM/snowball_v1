from __future__ import annotations

import json
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import FRONTEND_DIST, OUTPUT_DIR, ROOT
from . import scheduler
from .diff import available_dates, explain_diff, load_snapshot
from .runner import runner


@asynccontextmanager
async def lifespan(app: FastAPI):
    os.chdir(ROOT)  # stock_scores_v2 writes to relative output_screener/
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Snowball", lifespan=lifespan)


def _ai_scores() -> dict:
    """AI fraud/growth cache written by ai_scores.py (empty if not generated yet)."""
    path = OUTPUT_DIR / "ai_scores.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _ai_fields(entry: dict | None) -> dict:
    entry = entry or {}
    usage = entry.get("usage")
    cost = None
    if usage:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from ai_scores import estimate_cost

        cost = estimate_cost(usage, entry.get("model", ""))
    return {
        "aiUsage": usage,
        "aiCost": cost,
        "fraudScore": entry.get("fraudScore"),
        "growthScore": entry.get("growthScore"),
        "fraudReason": entry.get("fraudReason"),
        "growthReason": entry.get("growthReason"),
        "aiSources": entry.get("sources", []),
        "aiScoredAt": entry.get("scoredAt"),
    }


def _check_date(date: str) -> str:
    if date not in available_dates():
        raise HTTPException(404, f"No snapshot for {date}")
    return date


@app.get("/api/status")
def status():
    return {**runner.status(), "nextRun": scheduler.next_run(), "dates": available_dates()}


@app.post("/api/run")
def run_now(ai: bool = False):
    """ai=true also scores new/stale companies with OpenAI (paid, optional)."""
    if not runner.start(trigger="manual", ai=ai):
        raise HTTPException(409, "A run is already in progress")
    return {"started": True}


@app.get("/api/dates")
def dates():
    return available_dates()


@app.get("/api/scores")
def scores(date: str | None = None):
    all_dates = available_dates()
    if not all_dates:
        raise HTTPException(404, "No snapshots yet, run the screener first")
    date = _check_date(date) if date else all_dates[-1]
    snap = load_snapshot(date)
    ai = _ai_scores()
    stocks = [
        {"code": code, **entry, **_ai_fields(ai.get(code))}
        for code, entry in sorted(snap["stocks"].items(), key=lambda kv: (-kv[1]["score"], kv[1]["name"]))
    ]
    return {
        "date": date,
        "detailed": snap.get("schemaVersion", 1) >= 2,
        "generatedAt": snap.get("generatedAt"),
        "totalWeight": snap.get("totalWeight"),
        "screens": snap.get("screens", []),
        "stocks": stocks,
    }


@app.get("/api/diff")
def diff(from_: str | None = Query(None, alias="from"), to: str | None = None):
    all_dates = available_dates()
    if len(all_dates) < 2 and not (from_ and to):
        raise HTTPException(404, "Need at least two snapshots to compare")
    to = _check_date(to) if to else all_dates[-1]
    if from_:
        from_ = _check_date(from_)
    else:
        earlier = [d for d in all_dates if d < to]
        if not earlier:
            raise HTTPException(404, f"No snapshot earlier than {to}")
        from_ = earlier[-1]
    return explain_diff(from_, to)


@app.get("/api/stocks/{code}/history")
def stock_history(code: str):
    points = []
    for date in available_dates():
        entry = load_snapshot(date)["stocks"].get(code)
        points.append({"date": date, "score": entry["score"] if entry else None})
    if all(p["score"] is None for p in points):
        raise HTTPException(404, f"Unknown stock {code}")
    return points


# -- built React app (npm run build) --------------------------------------
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        candidate = (FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and FRONTEND_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
