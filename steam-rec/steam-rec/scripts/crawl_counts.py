"""Stage 3 prep: true review counts per game per HISTORY quarter (popularity).

Why: the capped crawl (215 / quarter) flattens popularity — 508 of 1,411 games hit the
ceiling. IUserReviewsService/GetAppReviews returns `total_matching` (and
query_summary.total_positive / total_negative) for the requested date range, so one
request with num_per_page=1 per (game, quarter) gives the true count.

By default only history quarters are fetched, so the popularity signal cannot leak
valid/test information (it also replaces SteamSpy's lifetime counts for MostPop / long-tail).
`--eval-periods` fetches the valid/test quarters into data/raw/review_counts_eval.jsonl;
those counts are used ONLY as evaluation weights (popularity-weighted metrics), never as
model input.
Counts include all languages and purchase types (same filters as the crawl).

Usage (from the repo root):  python -m scripts.crawl_counts [--eval-periods]
Output: data/raw/review_counts[_eval].jsonl, one line per (appid, window), resumable.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from pathlib import Path

import yaml

from scripts.pilot import load_env
from src.crawl.client import PoliteClient
from src.crawl.reviews import NEW_URL, PURCHASE_TYPE, quarter_windows, to_ts

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-periods", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "crawl_counts.log", encoding="utf-8")])
    log = logging.getLogger("crawl_counts")
    load_env(ROOT / ".env")
    key = os.environ.get("STEAM_API_KEY") or None
    cfg = yaml.safe_load(open(ROOT / "configs/crawl.yaml", encoding="utf-8"))
    rl = cfg["rate_limit"]

    pool = json.loads((ROOT / "data/raw/pool.json").read_text(encoding="utf-8"))
    h_end = to_ts(cfg["split"]["history_end"])
    allw = quarter_windows(cfg["time"]["start"], cfg["time"]["end"])
    if args.eval_periods:
        windows = [w for w in allw if w[1] >= h_end]
        out = ROOT / "data/raw/review_counts_eval.jsonl"
    else:
        windows = [w for w in allw if w[2] <= h_end]
        out = ROOT / "data/raw/review_counts.jsonl"
    done = set()
    if out.exists():
        with out.open(encoding="utf-8") as f:
            done = {(r["appid"], r["window"]) for r in map(json.loads, f)}
    client = PoliteClient(min_interval=rl["steam_min_interval"], max_retries=rl["max_retries"])
    todo = [(p["appid"], w) for p in pool for w in windows if (p["appid"], w[0]) not in done]
    log.info("%d windows %s; %d requests to do", len(windows), [w[0] for w in windows], len(todo))
    t0 = time.time()
    with out.open("a", encoding="utf-8") as f:
        for i, (appid, (label, lo, hi)) in enumerate(todo, 1):
            payload = {"appid": appid, "filter": 1, "languages": ["all"], "review_type": 0,
                       "purchase_type": PURCHASE_TYPE[cfg["reviews"]["purchase_type"]],
                       "num_per_page": 1, "cursor": "*",
                       "date_range_start": lo, "date_range_end": hi - 1}
            params = {"input_json": json.dumps(payload)}
            if key:
                params["key"] = key
            data = client.get_json(NEW_URL, params) or {}
            r = data.get("response", data) if isinstance(data, dict) else {}
            qs = r.get("query_summary") or {}
            row = {"appid": appid, "window": label, "total": r.get("total_matching"),
                   "positive": qs.get("total_positive"), "negative": qs.get("total_negative")}
            f.write(json.dumps(row) + "\n")
            f.flush()
            if i % 500 == 0 or i == len(todo):
                el = time.time() - t0
                log.info("%d/%d | %.1f min, ETA %.1f h | %s", i, len(todo), el / 60,
                         el / i * (len(todo) - i) / 3600, client.stats)


if __name__ == "__main__":
    main()
