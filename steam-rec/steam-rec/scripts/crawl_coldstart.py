"""Stage 3 prep: uncapped valid/test-period reviews for cold-start games.

Why: with the 215-reviews-per-quarter cap only ~60 test questions have a cold-start
target (decided 2026-12-04). Cold-start games (0 clean history interactions, from
data/processed/games.csv) are re-crawled WITHOUT the cap, only for the valid and test
quarters. History is untouched, so this adds no leakage.

These reviews go to a separate directory and are used ONLY for the separate cold-start
evaluation set; the main evaluation set keeps the capped crawl, otherwise cold-start
games would be over-represented as targets.

Usage (from the repo root, after `python -m scripts.clean`):
    python -m scripts.crawl_coldstart
Output: data/raw/reviews_coldstart/<appid>.jsonl (+ _state.jsonl), resumable.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import pandas as pd
import yaml

from scripts.pilot import load_env
from src.crawl.client import PoliteClient
from src.crawl.reviews import ReviewCrawler, quarter_windows, to_ts

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "crawl_coldstart.log", encoding="utf-8")])
    log = logging.getLogger("crawl_coldstart")
    load_env(ROOT / ".env")
    cfg = yaml.safe_load(open(ROOT / "configs/crawl.yaml", encoding="utf-8"))
    rl, rv, cs = cfg["rate_limit"], cfg["reviews"], cfg["coldstart_crawl"]

    games = pd.read_csv(ROOT / "data/processed/games.csv")
    cold = games[games["cold_start"]]
    log.info("cold-start games: %s", cold[["appid", "name"]].to_dict("records"))

    # valid + test quarters only
    start = to_ts(cfg["split"]["history_end"])
    windows = [w for w in quarter_windows(cfg["time"]["start"], cfg["time"]["end"]) if w[1] >= start]
    log.info("windows: %s", [w[0] for w in windows])

    client = PoliteClient(min_interval=rl["steam_min_interval"], max_retries=rl["max_retries"])
    crawler = ReviewCrawler(client, ROOT / "data/raw/reviews_coldstart", windows,
                            cs["per_window_cap"], rv["num_per_page"], rv["purchase_type"], "new",
                            os.environ.get("STEAM_API_KEY") or None, rv["old_backend_max_pages"])
    t0 = time.time()
    for _, g in cold.iterrows():
        got = crawler.crawl_app(int(g["appid"]))
        log.info("app %d (%s): +%d reviews | %.1f min | %s",
                 g["appid"], g["name"], got, (time.time() - t0) / 60, client.stats)


if __name__ == "__main__":
    main()
