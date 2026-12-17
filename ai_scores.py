"""AI fraud score + 5-year growth score for every company, via the OpenAI API.

fraudScore : 0 if the company or its promoters have a PROVEN / regulator-found
             fraud history, otherwise 1.
growthScore: 0-10 probability of growth over the next 5 years, judged purely on
             business quality (no financial numbers).

Results are cached in output_screener/ai_scores.json so each company is only
re-scored every `max_age_days`. Needs OPENAI_API_KEY (env or .env); without it
everything here quietly skips so the screener still runs.

Standalone use:  python ai_scores.py [--force] [--max-age-days N] [--limit N]
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

AI_SCORES_PATH = Path("output_screener") / "ai_scores.json"
SCORES_JSON_PATH = Path("output_screener") / "stock_scores_output.json"
DEFAULT_MODEL = "gpt-5-mini"
MAX_ATTEMPTS = 3

SYSTEM_PROMPT = """You are an equity research analyst covering Indian listed companies (NSE/BSE).
For the company you are given, return two judgements as JSON.

1) fraudScore (integer, 0 or 1)
   - 0 = the company, its promoters or its management have a PROVEN or regulator-found fraud history:
     confirmed accounting fraud or financial misstatement, SEBI / SFIO / ED / CBI action or orders for fraud
     or market manipulation, or court findings of fraud.
   - 1 = no such proven history. Rumours, short-seller reports, unproven allegations and minor or
     procedural penalties do NOT make it 0 - but mention them in fraudReason.
   - Use web search to check for past fraud. If you find nothing proven, the score is 1.
   - If you are not sure which company this is, score 1 and say so.

2) growthScore (integer 0-10)
   - The probability that this business grows meaningfully over the NEXT 5 YEARS, judged PURELY on
     business quality: industry tailwinds and size of the opportunity, competitive moat, market position,
     product/brand strength, management quality and track record, regulatory and technological outlook,
     and the cyclicality or disruption risk of the industry it operates in.
   - Do NOT use financial figures, ratios, valuation, share price or recent results. Quality analysis only.
   - 0 = very unlikely to grow, 10 = very likely to compound strongly. Use the whole range.

Keep each reason to 1-3 plain sentences. List the URLs you relied on in sources (may be empty)."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "fraudScore": {"type": "integer", "enum": [0, 1]},
        "fraudReason": {"type": "string"},
        "growthScore": {"type": "integer"},
        "growthReason": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["fraudScore", "fraudReason", "growthScore", "growthReason", "sources"],
    "additionalProperties": False,
}

_save_lock = threading.Lock()

# Estimated pricing in USD (verify against https://openai.com/api/pricing).
# (input, output) per 1M tokens, plus a flat fee per web search call. Override
# for any model with OPENAI_PRICE_INPUT / OPENAI_PRICE_OUTPUT (per 1M tokens)
# and OPENAI_PRICE_WEB_SEARCH (per call) in .env.
MODEL_PRICES = {
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "gpt-5-nano": (0.05, 0.40),
}
WEB_SEARCH_PRICE_PER_CALL = 0.01


def _prices(model: str) -> tuple[float, float, float] | None:
    """(input $/1M, output $/1M, $/search) or None when the model's price is unknown."""
    env_in, env_out = os.getenv("OPENAI_PRICE_INPUT"), os.getenv("OPENAI_PRICE_OUTPUT")
    if env_in and env_out:
        price_in, price_out = float(env_in), float(env_out)
    elif model in MODEL_PRICES:
        price_in, price_out = MODEL_PRICES[model]
    else:
        return None
    return price_in, price_out, float(os.getenv("OPENAI_PRICE_WEB_SEARCH") or WEB_SEARCH_PRICE_PER_CALL)


def estimate_cost(usage: dict[str, Any], model: str) -> float | None:
    prices = _prices(model)
    if prices is None:
        return None
    price_in, price_out, price_search = prices
    return (
        usage.get("inputTokens", 0) / 1e6 * price_in
        + usage.get("outputTokens", 0) / 1e6 * price_out
        + usage.get("webSearches", 0) * price_search
    )


def _usage_from(response) -> dict[str, int]:
    u = getattr(response, "usage", None)
    searches = sum(1 for item in (getattr(response, "output", None) or []) if getattr(item, "type", "") == "web_search_call")
    return {
        "inputTokens": int(getattr(u, "input_tokens", 0) or 0),
        "outputTokens": int(getattr(u, "output_tokens", 0) or 0),
        "webSearches": searches,
    }


def _fmt_cost(cost: float | None) -> str:
    return "n/a (unknown model price)" if cost is None else f"${cost:.4f}"


def usage_report(cache: dict[str, Any]) -> str:
    """One-line total of tokens and estimated cost over everything in the cache."""
    tin = tout = searches = n = 0
    cost: float | None = 0.0
    for entry in cache.values():
        usage = entry.get("usage")
        if not usage:
            continue
        n += 1
        tin += usage.get("inputTokens", 0)
        tout += usage.get("outputTokens", 0)
        searches += usage.get("webSearches", 0)
        c = estimate_cost(usage, entry.get("model", ""))
        cost = None if (c is None or cost is None) else cost + c
    return (f"{n} companies: {tin:,} input + {tout:,} output tokens ({tin + tout:,} total), "
            f"{searches} web searches, est. cost {_fmt_cost(cost)}")


def _make_client():
    """Return an OpenAI client, or None (with one printed reason) if unavailable."""
    load_dotenv()
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not api_key:
        print("[ai] skipped - OPENAI_API_KEY is not set (add it to .env to enable fraud/growth scores)")
        return None
    try:
        from openai import OpenAI
    except ImportError:
        print("[ai] skipped - the 'openai' package is not installed (uv add openai)")
        return None
    return OpenAI(api_key=api_key)


def load_cache(path: Path = AI_SCORES_PATH) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict[str, Any], path: Path = AI_SCORES_PATH) -> None:
    with _save_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _validate(data: dict[str, Any]) -> dict[str, Any]:
    fraud = int(data["fraudScore"])
    if fraud not in (0, 1):
        raise ValueError(f"fraudScore out of range: {fraud}")
    growth = max(0, min(10, int(data["growthScore"])))
    sources = [str(u) for u in data.get("sources", []) if str(u).startswith("http")]
    return {
        "fraudScore": fraud,
        "fraudReason": str(data.get("fraudReason", "")).strip(),
        "growthScore": growth,
        "growthReason": str(data.get("growthReason", "")).strip(),
        "sources": sources,
    }


def score_company(client, name: str, code: str, sector: str, model: str) -> dict[str, Any]:
    """One Responses API call (with web search) for one company. Retries on
    API/JSON errors; raises the last error if every attempt fails."""
    prompt = (
        f"Company: {name}\nExchange code (screener.in): {code}\nSector: {sector or 'unknown'}\n"
        f"Screener page: https://www.screener.in/company/{code}/"
    )
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.responses.create(
                model=model,
                instructions=SYSTEM_PROMPT,
                input=prompt,
                tools=[{"type": "web_search"}],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "company_assessment",
                        "schema": RESPONSE_SCHEMA,
                        "strict": True,
                    }
                },
            )
            return {**_validate(json.loads(response.output_text)), "usage": _usage_from(response)}
        except Exception as error:  # noqa: BLE001 - API, network and parse errors all retry
            last_error = error
            if attempt < MAX_ATTEMPTS:
                time.sleep(2 * attempt)
    raise RuntimeError(str(last_error))


def _is_fresh(entry: dict[str, Any] | None, max_age_days: int) -> bool:
    if not entry or not entry.get("scoredAt"):
        return False
    try:
        scored = datetime.datetime.fromisoformat(entry["scoredAt"])
    except ValueError:
        return False
    return (datetime.datetime.now() - scored).days < max_age_days


def update_ai_scores(
    stocks: list[dict[str, Any]],
    max_age_days: int = 30,
    workers: int = 4,
    force: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    """Score every stock that has no fresh cache entry; returns the full cache.
    Never raises: with no key/package it returns the existing cache untouched."""
    cache = load_cache()
    client = _make_client()
    if client is None:
        return cache

    model = (os.getenv("OPENAI_MODEL") or DEFAULT_MODEL).strip()
    todo = [s for s in stocks if force or not _is_fresh(cache.get(s["code"]), max_age_days)]
    if limit is not None:
        todo = todo[:limit]
    if not todo:
        print(f"[ai] all {len(stocks)} companies already have a fresh fraud/growth score (cache {AI_SCORES_PATH})")
        return cache

    print(f"[ai] scoring {len(todo)} of {len(stocks)} companies with {model} ({workers} workers)...")
    done = failed = 0
    run_in = run_out = run_searches = 0
    run_cost: float | None = 0.0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(score_company, client, s["name"], s["code"], s.get("sector", ""), model): s for s in todo
        }
        for future in as_completed(futures):
            stock = futures[future]
            try:
                result = future.result()
            except Exception as error:  # noqa: BLE001
                failed += 1
                print(f"[ai] FAILED {stock['name']} ({stock['code']}): {error}")
                continue
            done += 1
            cache[stock["code"]] = {
                "name": stock["name"],
                **result,
                "model": model,
                "scoredAt": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            _save_cache(cache)
            usage = result["usage"]
            cost = estimate_cost(usage, model)
            run_in += usage["inputTokens"]
            run_out += usage["outputTokens"]
            run_searches += usage["webSearches"]
            run_cost = None if (cost is None or run_cost is None) else run_cost + cost
            print(f"[ai] {done + failed}/{len(todo)} {stock['name']}: fraud={result['fraudScore']} growth={result['growthScore']}/10 "
                  f"| {usage['inputTokens'] + usage['outputTokens']:,} tokens, {_fmt_cost(cost)}")

    print(f"[ai] done - {done} scored, {failed} failed (failed ones are retried on the next run)")
    print(f"[ai] this run: {run_in:,} input + {run_out:,} output tokens ({run_in + run_out:,} total), "
          f"{run_searches} web searches, est. cost {_fmt_cost(run_cost)} (failed attempts not counted)")
    return cache


def attach_ai_scores(result: dict[str, Any], cache: dict[str, Any]) -> None:
    """Copy the AI fields onto each stock in result['stocks'] (blank if unscored)."""
    for stock in result["stocks"]:
        entry = cache.get(stock["code"]) or {}
        stock["fraudScore"] = entry.get("fraudScore", "")
        stock["growthScore"] = entry.get("growthScore", "")
        stock["fraudReason"] = entry.get("fraudReason", "")
        stock["growthReason"] = entry.get("growthReason", "")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score companies for fraud history and 5-year growth quality via OpenAI.")
    parser.add_argument("--force", action="store_true", help="Re-score even companies with a fresh cached score")
    parser.add_argument("--max-age-days", type=int, default=30, help="Re-score entries older than this (default 30)")
    parser.add_argument("--limit", type=int, default=None, help="Only score the first N pending companies (for testing)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--usage", action="store_true", help="Just print total tokens and estimated cost of everything scored so far")
    args = parser.parse_args()

    if args.usage:
        load_dotenv()
        print(usage_report(load_cache()))
        raise SystemExit(0)

    if not SCORES_JSON_PATH.exists():
        raise SystemExit(f"{SCORES_JSON_PATH} not found - run stock_scores_v2.py first")
    stocks_in = json.loads(SCORES_JSON_PATH.read_text(encoding="utf-8"))["stocks"]
    update_ai_scores(stocks_in, max_age_days=args.max_age_days, workers=args.workers, force=args.force, limit=args.limit)
