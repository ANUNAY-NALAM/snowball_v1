"""Runs stock_scores_v2.run_pipeline in a background thread, one run at a time,
and keeps a small record of recent runs + a live log tail for the UI."""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import sys
import threading
import traceback
from collections import deque
from typing import Any

from . import HISTORY_DIR, ROOT

RUNS_PATH = HISTORY_DIR / "runs.json"
MAX_RUNS_KEPT = 50
LOG_LINES = 300


class _Tee:
    """File-like that appends complete lines to a deque (and the real stdout)."""

    def __init__(self, sink: deque, passthrough) -> None:
        self.sink, self.passthrough, self._buf = sink, passthrough, ""

    def write(self, text: str) -> int:
        self.passthrough.write(text)
        self._buf += text
        *lines, self._buf = self._buf.split("\n")
        self.sink.extend(line.rstrip() for line in lines if line.strip())
        return len(text)

    def flush(self) -> None:
        self.passthrough.flush()


class Runner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._log: deque[str] = deque(maxlen=LOG_LINES)
        self._current: dict[str, Any] | None = None

    # -- state -------------------------------------------------------------
    def is_running(self) -> bool:
        return self._lock.locked()

    def runs(self) -> list[dict[str, Any]]:
        if not RUNS_PATH.exists():
            return []
        try:
            return json.loads(RUNS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []

    def status(self) -> dict[str, Any]:
        runs = self.runs()
        return {
            "running": self.is_running(),
            "current": self._current if self.is_running() else None,
            "last": runs[-1] if runs else None,
            "log": list(self._log),
        }

    # -- running -----------------------------------------------------------
    def start(self, trigger: str = "manual", ai: bool | None = None) -> bool:
        """Kick off a run in a background thread. Returns False if one is already running.
        `ai` turns the (paid) OpenAI fraud/growth scoring on for this run; None uses
        the SNOWBALL_AI_SCORES env default (off unless set to 1/true)."""
        if not self._lock.acquire(blocking=False):
            return False
        if ai is None:
            ai = os.getenv("SNOWBALL_AI_SCORES", "").strip().lower() in ("1", "true", "yes", "on")
        self._log.clear()
        self._current = {"startedAt": datetime.datetime.now().isoformat(timespec="seconds"), "trigger": trigger, "ai": ai}
        threading.Thread(target=self._run, args=(trigger, ai), daemon=True, name="snowball-run").start()
        return True

    def _run(self, trigger: str, ai: bool = False) -> None:
        record: dict[str, Any] = {**self._current, "status": "running"}
        try:
            os.chdir(ROOT)
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            import stock_scores_v2 as ss

            with contextlib.redirect_stdout(_Tee(self._log, sys.__stdout__)):
                # The app shows every stock (min_appearances=1); AI scoring is opt-in.
                summary = ss.run_pipeline(refresh=True, min_appearances=1, ai=ai)
            record.update(status="succeeded", summary=summary)
        except BaseException as error:  # noqa: BLE001 - record any failure, never kill the thread silently
            self._log.append(f"ERROR: {error}")
            self._log.extend(traceback.format_exc().splitlines()[-6:])
            record.update(status="failed", error=str(error))
        finally:
            record["finishedAt"] = datetime.datetime.now().isoformat(timespec="seconds")
            self._save(record)
            self._lock.release()

    def _save(self, record: dict[str, Any]) -> None:
        runs = (self.runs() + [record])[-MAX_RUNS_KEPT:]
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        RUNS_PATH.write_text(json.dumps(runs, indent=2), encoding="utf-8")


runner = Runner()
