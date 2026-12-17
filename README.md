Code to get live screener screens and rank them and get score 
-->update code in stock_scores.py 
-->then compare_daily_scores.py



## Snowball (dashboard)

A FastAPI + React app that runs `stock_scores_v2.py` daily, shows the latest
scores, and explains every score change versus the previous run (screens
entered/left, screens that failed to fetch, weight edits, total-weight
re-normalization).

    # one-time
    uv sync
    cd frontend && npm install && npm run build && cd ..

    # run the app (dashboard + daily scheduler) at http://127.0.0.1:8000
    uv run python -m snowball

- Daily run time: set `SNOWBALL_RUN_TIME=HH:MM` (local time, default `18:30`) in `.env`.
  If the app starts after that time and today has no snapshot, it runs once to catch up.
  The scheduler only runs while the app is running. "Run now" in the header triggers a run any time.
- Scheduled runs always re-fetch every screen (`refresh=True`).
- Frontend dev with hot reload: `uv run python -m snowball` plus `cd frontend && npm run dev`.
- Snapshots written before Snowball have no screen membership, so their diffs show
  "older snapshot" instead of a reason. `uv run python -m snowball.backfill [date]` rebuilds a
  snapshot from cached screens when they were fetched that same day.
- Diff-engine check: `uv run python tests/test_diff.py`.
