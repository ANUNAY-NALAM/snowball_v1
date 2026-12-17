"""Daily schedule. The time comes from SNOWBALL_RUN_TIME (HH:MM, local time,
default 18:30), read from the environment or the project's .env."""

from __future__ import annotations

import datetime
import os

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

from . import ROOT
from .diff import available_dates
from .runner import runner

JOB_ID = "daily-screener-run"
DEFAULT_RUN_TIME = "18:30"

scheduler = BackgroundScheduler()


def run_time() -> tuple[int, int]:
    load_dotenv(ROOT / ".env")
    raw = os.getenv("SNOWBALL_RUN_TIME", DEFAULT_RUN_TIME).strip()
    try:
        hour, minute = (int(x) for x in raw.split(":"))
        if not (0 <= hour < 24 and 0 <= minute < 60):
            raise ValueError
    except ValueError:
        print(f"[snowball] bad SNOWBALL_RUN_TIME {raw!r}, using {DEFAULT_RUN_TIME}")
        hour, minute = (int(x) for x in DEFAULT_RUN_TIME.split(":"))
    return hour, minute


def start() -> None:
    hour, minute = run_time()
    scheduler.add_job(
        runner.start, CronTrigger(hour=hour, minute=minute), kwargs={"trigger": "scheduled"},
        id=JOB_ID, replace_existing=True, misfire_grace_time=3600, coalesce=True,
    )
    scheduler.start()
    print(f"[snowball] daily run scheduled for {hour:02d}:{minute:02d} local time")

    # Catch-up: app started after today's run time and no snapshot exists yet.
    now = datetime.datetime.now()
    today = now.date().isoformat()
    dates = available_dates()
    if now.time() >= datetime.time(hour, minute) and (not dates or dates[-1] < today):
        print("[snowball] no snapshot for today yet, running catch-up")
        runner.start(trigger="catch-up")


def stop() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


def next_run() -> str | None:
    job = scheduler.get_job(JOB_ID) if scheduler.running else None
    return job.next_run_time.isoformat(timespec="seconds") if job and job.next_run_time else None
