"""Explained diff between two stock_scores_v2.py snapshots.

A stock's score is  weightedAppearances / totalWeight * 100,  so the move
between two runs splits exactly into:

  screen effect         = (w2 - w1) / T2 * 100      which screens it entered / left
  normalization effect  = w1 * (1/T2 - 1/T1) * 100  the total weight T changed
                                                    (screen failed/added/removed, weight edit)

Screen effect + normalization effect == w2/T2 - w1/T1 (before score rounding).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import HISTORY_DIR

LEGACY_REASON = "Detailed reason unavailable: older snapshot without screen membership."
INFERRED_NOTE = (
    "The earlier snapshot didn't record which screens each stock was in, so screen reasons are inferred "
    "from the score change and today's screen membership and weights. New stocks are exact; a removal "
    "can only be narrowed to a few candidate screens."
)
EPS = 0.005


def available_dates(history_dir: Path = HISTORY_DIR) -> list[str]:
    return sorted(p.stem.removeprefix("scores_") for p in history_dir.glob("scores_*.json"))


def load_snapshot(date: str, history_dir: Path = HISTORY_DIR) -> dict[str, Any]:
    path = history_dir / f"scores_{date}.json"
    if not path.exists():
        raise FileNotFoundError(f"No snapshot for {date}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def is_v2(snapshot: dict[str, Any]) -> bool:
    return snapshot.get("schemaVersion", 1) >= 2


def _screen_meta(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in snapshot.get("screens", [])}


def _active_weight(meta: dict[str, Any] | None) -> float | None:
    """Weight a screen contributed in a snapshot, or None if it didn't count
    (absent from the screen list, or failed to fetch)."""
    if meta is None or meta.get("status") != "ok":
        return None
    return float(meta["weight"])


def _title(sid: str, *metas: dict[str, dict[str, Any]]) -> str:
    for m in metas:
        if sid in m:
            return m[sid]["title"]
    return sid


def _fmt(x: float) -> str:
    return f"{x:g}"


def _explain_stock(
    e1: dict[str, Any] | None,
    e2: dict[str, Any] | None,
    meta1: dict[str, dict[str, Any]],
    meta2: dict[str, dict[str, Any]],
    t1: float,
    t2: float,
) -> dict[str, Any]:
    """Reasons + effect split for one stock, given two v2 snapshots."""
    ids1 = set(e1["screens"]) if e1 else set()
    ids2 = set(e2["screens"]) if e2 else set()
    w1 = float(e1["weightedAppearances"]) if e1 else 0.0
    w2 = float(e2["weightedAppearances"]) if e2 else 0.0

    reasons: list[dict[str, Any]] = []

    def pts(weight: float) -> float:
        return weight / t2 * 100 if t2 else 0.0

    for sid in sorted(ids2 - ids1):
        w = _active_weight(meta2.get(sid)) or 0.0
        title = _title(sid, meta2, meta1)
        if sid not in meta1:
            text = f"Added to new screen {title} (w{_fmt(w)}): {pts(w):+.2f}"
        elif meta1[sid].get("status") != "ok":
            text = f"Back in {title} (w{_fmt(w)}), screen recovered: {pts(w):+.2f}"
        else:
            text = f"Added to {title} (w{_fmt(w)}): {pts(w):+.2f}"
        reasons.append({"kind": "entered", "screenId": sid, "screen": title, "weight": w,
                        "impact": round(pts(w), 2), "text": text})

    for sid in sorted(ids1 - ids2):
        w = _active_weight(meta1.get(sid)) or 0.0
        m2 = meta2.get(sid)
        title = _title(sid, meta1, meta2)
        if m2 is None:
            kind, text = "screen_removed", f"Lost {title} (w{_fmt(w)}), screen removed from list: {-pts(w):+.2f}"
        elif m2.get("status") != "ok":
            kind, text = "screen_failed", f"Lost {title} (w{_fmt(w)}), screen failed to fetch: {-pts(w):+.2f}"
        else:
            kind, text = "left", f"Removed from {title} (w{_fmt(w)}): {-pts(w):+.2f}"
        reasons.append({"kind": kind, "screenId": sid, "screen": title, "weight": w,
                        "impact": round(-pts(w), 2), "text": text})

    for sid in sorted(ids1 & ids2):
        a, b = _active_weight(meta1.get(sid)), _active_weight(meta2.get(sid))
        if a is not None and b is not None and abs(a - b) > 1e-9:
            title = _title(sid, meta2, meta1)
            reasons.append({"kind": "weight_change", "screenId": sid, "screen": title, "weight": b - a,
                            "impact": round(pts(b - a), 2),
                            "text": f"{title} weight {_fmt(a)} -> {_fmt(b)}: {pts(b - a):+.2f}"})

    screen_effect = (w2 - w1) / t2 * 100 if t2 else 0.0
    norm_effect = w1 * ((1 / t2 if t2 else 0.0) - (1 / t1 if t1 else 0.0)) * 100
    if e1 and e2 and abs(norm_effect) >= EPS:
        reasons.append({"kind": "normalization", "screen": None, "weight": t2 - t1,
                        "impact": round(norm_effect, 2),
                        "text": f"Total weight {_fmt(t1)} -> {_fmt(t2)} shifts score {norm_effect:+.2f}"})

    return {
        "screenEffect": round(screen_effect, 2),
        "normalizationEffect": round(norm_effect, 2),
        "reasons": reasons,
    }


MAX_CANDIDATE_NAMES = 4


def _subsets_summing_to(items: list[tuple[str, int]], target: int, max_size: int = 4, cap: int = 50) -> list[tuple[str, ...]]:
    """All subsets (<= max_size) of (screen_id, weight-in-tenths) whose weights sum to target."""
    found: list[tuple[str, ...]] = []

    def dfs(start: int, remaining: int, chosen: tuple[str, ...]) -> None:
        if len(found) >= cap:
            return
        if remaining == 0 and chosen:
            found.append(chosen)
            return
        if remaining <= 0 or len(chosen) >= max_size:
            return
        for i in range(start, len(items)):
            sid, w = items[i]
            if w <= remaining:
                dfs(i + 1, remaining - w, chosen + (sid,))

    dfs(0, target, ())
    return found


def _infer_stock(
    e1: dict[str, Any] | None,
    e2: dict[str, Any] | None,
    meta2: dict[str, dict[str, Any]],
    t2: float,
) -> dict[str, Any]:
    """Best-effort reasons when the OLDER snapshot has no screen membership
    (v1) but the newer one does. Score = weight/T*100, so the old score gives
    the weight the stock carried; the gap to today's weight is the weight of
    the screens it gained/lost. Gains must come from screens it is in today;
    for losses we can only narrow to screens it is not in today. Assumes the
    screen set and weights did not change since the older snapshot."""
    titles = {sid: m["title"] for sid, m in meta2.items()}
    weights = {sid: int(round(float(m["weight"]) * 10)) for sid, m in meta2.items() if m.get("status") == "ok"}
    cur = [sid for sid in (e2["screens"] if e2 else []) if sid in weights]
    note = "inferred, no earlier screen membership"
    reasons: list[dict[str, Any]] = []

    def pts(tenths: int) -> float:
        return tenths / 10 / t2 * 100 if t2 else 0.0

    if e2 and not e1:  # new stock: it was in no screen before, so every current screen is new
        for sid in cur:
            reasons.append({"kind": "entered", "screenId": sid, "screen": titles[sid], "weight": weights[sid] / 10,
                            "impact": round(pts(weights[sid]), 2),
                            "text": f"Added to {titles[sid]} (w{_fmt(weights[sid] / 10)}): {pts(weights[sid]):+.2f}"})
        return {"screenEffect": None, "normalizationEffect": None, "reasons": reasons, "inferred": True}

    w1 = int(round(e1["score"] * t2 / 100 * 10))
    if not e2:  # dropped
        reasons.append({"kind": "dropped_inferred", "screenIds": [], "impact": round(-pts(w1), 2),
                        "text": f"No longer in any screen (was in screens worth w{_fmt(w1 / 10)}): {-pts(w1):+.2f} ({note})"})
        return {"screenEffect": None, "normalizationEffect": None, "reasons": reasons, "inferred": True}

    delta = int(round(float(e2["weightedAppearances"]) * 10)) - w1
    if delta == 0:
        return {"screenEffect": None, "normalizationEffect": None, "reasons": [], "inferred": True}

    gained = delta > 0
    pool_ids = cur if gained else [sid for sid in weights if sid not in set(cur)]
    candidates = _subsets_summing_to([(sid, weights[sid]) for sid in pool_ids], abs(delta))
    verb, kind = ("Added to", "entered") if gained else ("Removed from", "left")
    impact = round(pts(delta), 2)

    if len(candidates) == 1:
        for sid in candidates[0]:
            reasons.append({"kind": kind, "screenId": sid, "screen": titles[sid], "weight": weights[sid] / 10,
                            "impact": round(pts(weights[sid]) * (1 if gained else -1), 2), "inferred": True,
                            "text": f"{verb} {titles[sid]} (w{_fmt(weights[sid] / 10)}): "
                                    f"{pts(weights[sid]) * (1 if gained else -1):+.2f} ({note})"})
    elif candidates:
        ids = sorted({sid for c in candidates for sid in c}, key=lambda i: titles[i].lower())
        names = ", ".join(titles[i] for i in ids[:MAX_CANDIDATE_NAMES])
        more = f" +{len(ids) - MAX_CANDIDATE_NAMES} more" if len(ids) > MAX_CANDIDATE_NAMES else ""
        reasons.append({"kind": f"{kind}_inferred", "screenIds": ids, "impact": impact,
                        "text": f"{verb} screens worth w{_fmt(abs(delta) / 10)}, among: {names}{more}: {impact:+.2f} ({note})"})
    else:
        reasons.append({"kind": "legacy", "text": "Screen weights probably changed since the older snapshot; no screen combination explains this move."})
    return {"screenEffect": None, "normalizationEffect": None, "reasons": reasons, "inferred": True}


def _run_reasons(s1: dict[str, Any], s2: dict[str, Any]) -> list[dict[str, Any]]:
    """Run-level changes: screens added/removed/failed/recovered, weight edits,
    and which stocks joined/left each screen between the two runs."""
    meta1, meta2 = _screen_meta(s1), _screen_meta(s2)
    out: list[dict[str, Any]] = []

    for sid, m in meta2.items():
        old = meta1.get(sid)
        if old is None:
            out.append({"kind": "screen_added", "text": f"Screen added: {m['title']} (w{_fmt(m['weight'])})"})
        elif m["status"] != "ok" and old["status"] == "ok":
            out.append({"kind": "screen_failed",
                        "text": f"Screen failed to fetch: {m['title']} (its stocks lose w{_fmt(old['weight'])})"})
        elif m["status"] == "ok" and old["status"] != "ok":
            out.append({"kind": "screen_recovered", "text": f"Screen recovered: {m['title']}"})
        elif abs(float(m["weight"]) - float(old["weight"])) > 1e-9:
            out.append({"kind": "weight_change",
                        "text": f"Weight changed: {m['title']} {_fmt(old['weight'])} -> {_fmt(m['weight'])}"})
    for sid, m in meta1.items():
        if sid not in meta2:
            out.append({"kind": "screen_removed", "text": f"Screen removed: {m['title']}"})

    t1, t2 = s1.get("totalWeight"), s2.get("totalWeight")
    if t1 is not None and t2 is not None and abs(t1 - t2) > 1e-9:
        out.append({"kind": "total_weight",
                    "text": f"Total weight {_fmt(t1)} -> {_fmt(t2)}: every score is re-normalized"})

    # Membership churn for screens that were healthy in both runs
    members1: dict[str, set[str]] = {}
    members2: dict[str, set[str]] = {}
    for code, e in s1["stocks"].items():
        for sid in e.get("screens", []):
            members1.setdefault(sid, set()).add(code)
    for code, e in s2["stocks"].items():
        for sid in e.get("screens", []):
            members2.setdefault(sid, set()).add(code)
    names = {c: e["name"] for snap in (s1, s2) for c, e in snap["stocks"].items()}
    for sid, m in meta2.items():
        if m["status"] != "ok" or meta1.get(sid, {}).get("status") != "ok":
            continue
        joined = sorted(members2.get(sid, set()) - members1.get(sid, set()))
        left = sorted(members1.get(sid, set()) - members2.get(sid, set()))
        if joined or left:
            out.append({
                "kind": "membership",
                "screen": m["title"],
                "joined": [{"code": c, "name": names[c]} for c in joined],
                "left": [{"code": c, "name": names[c]} for c in left],
                "text": f"{m['title']}: +{len(joined)} / -{len(left)} stocks",
            })
    return out


def explain_diff(date1: str, date2: str, history_dir: Path = HISTORY_DIR) -> dict[str, Any]:
    s1, s2 = load_snapshot(date1, history_dir), load_snapshot(date2, history_dir)
    detailed = is_v2(s1) and is_v2(s2)
    inferred = not detailed and is_v2(s2)  # older snapshot lacks membership: infer from today's
    stocks1, stocks2 = s1["stocks"], s2["stocks"]

    if detailed:
        meta1, meta2 = _screen_meta(s1), _screen_meta(s2)
        t1, t2 = float(s1["totalWeight"]), float(s2["totalWeight"])
    elif inferred:
        meta2, t2 = _screen_meta(s2), float(s2["totalWeight"])

    rows: list[dict[str, Any]] = []
    for code in set(stocks1) | set(stocks2):
        e1, e2 = stocks1.get(code), stocks2.get(code)
        ref = e2 or e1
        status = "common" if e1 and e2 else ("new" if e2 else "dropped")
        sc1 = e1["score"] if e1 else None
        sc2 = e2["score"] if e2 else None
        row: dict[str, Any] = {
            "code": code,
            "name": ref["name"],
            "sector": ref.get("sector", ""),
            "scoreBefore": sc1,
            "scoreAfter": sc2,
            "diff": round(sc2 - sc1, 2) if sc1 is not None and sc2 is not None else None,
            "status": status,
            "screensBefore": e1.get("screens", []) if e1 else [],
            "screensAfter": e2.get("screens", []) if e2 else [],
        }
        if detailed:
            row.update(_explain_stock(e1, e2, meta1, meta2, t1, t2))
        elif inferred:
            row.update(_infer_stock(e1, e2, meta2, t2))
        else:
            row.update({"screenEffect": None, "normalizationEffect": None,
                        "reasons": [{"kind": "legacy", "text": LEGACY_REASON}]})
        rows.append(row)

    rows.sort(key=lambda r: (r["diff"] is None, -abs(r["diff"]) if r["diff"] is not None else 0, r["name"]))

    moved = [r for r in rows if r["status"] == "common" and r["diff"]]
    summary = {
        "compared": len(rows),
        "moved": len(moved),
        "unchanged": sum(1 for r in rows if r["status"] == "common" and not r["diff"]),
        "new": sum(1 for r in rows if r["status"] == "new"),
        "dropped": sum(1 for r in rows if r["status"] == "dropped"),
        "gainers": sum(1 for r in moved if r["diff"] > 0),
        "losers": sum(1 for r in moved if r["diff"] < 0),
    }
    return {
        "date1": date1,
        "date2": date2,
        "detailed": detailed,
        "inferred": inferred,
        "summary": summary,
        "screens": sorted(
            {**_screen_meta(s1), **_screen_meta(s2)}.values(), key=lambda m: m["title"].lower()
        ),
        "runReasons": _run_reasons(s1, s2) if detailed else [{"kind": "legacy", "text": INFERRED_NOTE if inferred else LEGACY_REASON}],
        "rows": rows,
    }
