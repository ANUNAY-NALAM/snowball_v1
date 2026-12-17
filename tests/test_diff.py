"""Run with: uv run python tests/test_diff.py"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snowball.diff import explain_diff


def snap(date, screens, members):
    """screens: {id: (weight, status)}, members: {code: [screen ids]}"""
    total = sum(w for w, st in screens.values() if st == "ok")
    stocks = {}
    for code, ids in members.items():
        ids = [i for i in ids if screens[i][1] == "ok"]
        if not ids:
            continue
        w = sum(screens[i][0] for i in ids)
        stocks[code] = {"name": code.title(), "sector": "X", "score": round(w / total * 100, 2),
                        "screens": ids, "appearances": len(ids), "weightedAppearances": w}
    return {
        "schemaVersion": 2, "date": date, "totalWeight": total,
        "screens": [{"id": i, "title": f"Screen {i}", "url": "", "weight": w, "stockCount": 0, "status": st}
                    for i, (w, st) in screens.items()],
        "stocks": stocks,
    }


def main():
    day1 = snap("2026-01-01", {"a": (1.0, "ok"), "b": (1.5, "ok"), "c": (1.0, "ok")},
                {"ENTER": ["a"], "LEAVE": ["a", "b"], "STAY": ["a", "c"], "GONE": ["c"], "ONLYB": ["b"]})
    # day2: ENTER joins b; LEAVE leaves b; c fails (GONE drops, STAY loses c, total weight shrinks)
    day2 = snap("2026-01-02", {"a": (1.0, "ok"), "b": (1.5, "ok"), "c": (1.0, "failed")},
                {"ENTER": ["a", "b"], "LEAVE": ["a"], "STAY": ["a", "c"], "GONE": ["c"], "ONLYB": ["b"], "NEW": ["a", "b"]})

    with tempfile.TemporaryDirectory() as tmp:
        for s in (day1, day2):
            Path(tmp, f"scores_{s['date']}.json").write_text(json.dumps(s))
        d = explain_diff("2026-01-01", "2026-01-02", Path(tmp))

    rows = {r["code"]: r for r in d["rows"]}
    assert d["detailed"]

    for code, r in rows.items():
        if r["status"] == "common":
            total = r["screenEffect"] + r["normalizationEffect"]
            assert abs(total - r["diff"]) <= 0.02, (code, total, r["diff"])

    assert any(x["kind"] == "entered" for x in rows["ENTER"]["reasons"])
    assert any(x["kind"] == "left" for x in rows["LEAVE"]["reasons"])
    assert any(x["kind"] == "screen_failed" for x in rows["STAY"]["reasons"])
    assert rows["GONE"]["status"] == "dropped"
    assert any(x["kind"] == "screen_failed" for x in rows["GONE"]["reasons"])
    assert rows["NEW"]["status"] == "new"
    # ONLYB's own screens didn't change: the move is pure normalization
    assert rows["ONLYB"]["screenEffect"] == 0 and rows["ONLYB"]["normalizationEffect"] != 0
    assert any(x["kind"] == "normalization" for x in rows["ONLYB"]["reasons"])
    assert any(x["kind"] == "screen_failed" for x in d["runReasons"])
    enter = next(x for x in rows["ENTER"]["reasons"] if x["kind"] == "entered")
    assert enter["screenId"] == "b" and enter["impact"] > 0 and "Added to Screen b" in enter["text"]
    print("ok")


if __name__ == "__main__":
    main()
