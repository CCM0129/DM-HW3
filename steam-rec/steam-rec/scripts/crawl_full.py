"""Stage 1 full crawl: appdetails -> pool split (A/B) -> reviews for every pool game.

Usage (from the repo root):
    python -m scripts.crawl_full                    # all steps
    python -m scripts.crawl_full --until pool       # stop after writing data/raw/pool.json

Every step is resumable: re-run the same command after an interruption.

Outputs
    data/raw/appdetails.jsonl        store metadata (also used for the KG in Stage 4)
    data/raw/pool.json               final game pool with pool label A/B and release date
    data/raw/pool_summary.json       counts + exclusion reasons (for the paper)
    data/raw/reviews/<appid>.jsonl   reviews, same format as the pilot
    crawl_full.log
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import time
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

from scripts.pilot import load_env
from src.crawl.appdetails import crawl_appdetails, parse_release_date
from src.crawl.client import PoliteClient
from src.crawl.reviews import ReviewCrawler, quarter_windows
from src.crawl.steamspy import fetch_all_pages

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"


def n_reviews(app: dict) -> int:
    return int(app.get("positive") or 0) + int(app.get("negative") or 0)


def build_pool(apps: list[dict], details: dict[int, dict], pc: dict) -> tuple[list[dict], dict]:
    a_end = date.fromisoformat(pc["new_release_start"])
    b_end = date.fromisoformat(pc["new_release_end"])
    pool, excluded = [], Counter()
    for app in sorted(apps, key=n_reviews, reverse=True):
        nrev = n_reviews(app)
        if nrev < pc["main_pool_min_reviews"]:
            continue
        appid = int(app["appid"])
        d = (details.get(appid) or {}).get("data")
        if not d:
            excluded["appdetails_failed"] += 1
            continue
        if d.get("type") != "game":
            excluded[f"type_{d.get('type')}"] += 1
            continue
        rel = parse_release_date(d.get("release_date"))
        if rel is None:
            excluded["release_date_unknown"] += 1
            continue
        if rel < a_end:
            label = "A"
        elif rel < b_end:
            if nrev < pc["new_release_min_reviews"]:
                excluded["B_too_few_reviews"] += 1
                continue
            label = "B"
        else:
            excluded["released_after_window"] += 1
            continue
        pool.append({"appid": appid, "name": d.get("name"), "pool": label,
                     "release_date": rel.isoformat(), "n_reviews_steamspy": nrev})
    summary = {"n_pool": len(pool), "by_pool": dict(Counter(p["pool"] for p in pool)),
               "excluded": dict(excluded), "min_reviews": pc["main_pool_min_reviews"],
               "note": "n_reviews_steamspy is SteamSpy's current lifetime count "
                       "(snapshot 2026-12-03); see Limitations"}
    return pool, summary


def seed_from_pilot(pool_ids: set[int], n_windows: int, out_dir: Path, log) -> None:
    """Reuse pilot crawls (same windows / cap) instead of re-downloading them."""
    src = RAW / "reviews_pilot"
    if not (src / "_state.jsonl").exists():
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    dst_state = out_dir / "_state.jsonl"
    already = set()
    if dst_state.exists():
        already = {json.loads(l)["appid"] for l in dst_state.read_text().splitlines() if l.strip()}
    lines_by_app: dict[int, list[str]] = {}
    for line in (src / "_state.jsonl").read_text().splitlines():
        if line.strip():
            lines_by_app.setdefault(int(json.loads(line)["appid"]), []).append(line)
    copied = 0
    with dst_state.open("a", encoding="utf-8") as st:
        for appid, lines in lines_by_app.items():
            ok = [l for l in lines if json.loads(l)["status"] == "ok"]
            if appid in pool_ids and appid not in already and len(ok) == n_windows:
                shutil.copy(src / f"{appid}.jsonl", out_dir / f"{appid}.jsonl")
                st.write("\n".join(ok) + "\n")
                copied += 1
    log.info("seeded %d games from the pilot crawl", copied)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs/crawl.yaml"))
    ap.add_argument("--until", choices=["appdetails", "pool", "reviews"], default="reviews")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "crawl_full.log", encoding="utf-8")])
    log = logging.getLogger("crawl_full")
    load_env(ROOT / ".env")
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    key = os.environ.get("STEAM_API_KEY") or None
    rl, rv, pc = cfg["rate_limit"], cfg["reviews"], cfg["pool"]

    # 1) SteamSpy list (cached) -> candidates with enough reviews
    apps = fetch_all_pages(pc["steamspy_pages"], RAW / "steamspy_all.json",
                           interval=rl["steamspy_all_interval"])
    cand = [int(a["appid"]) for a in sorted(apps, key=n_reviews, reverse=True)
            if n_reviews(a) >= pc["main_pool_min_reviews"]]
    log.info("candidates: %d apps with >= %d reviews", len(cand), pc["main_pool_min_reviews"])

    # 2) appdetails
    details = crawl_appdetails(PoliteClient(min_interval=rl["appdetails_min_interval"],
                                            max_retries=rl["max_retries"]),
                               cand, RAW / "appdetails.jsonl")
    if args.until == "appdetails":
        return

    # 3) pool split
    pool, summary = build_pool(apps, details, pc)
    (RAW / "pool.json").write_text(json.dumps(pool, ensure_ascii=False, indent=1), encoding="utf-8")
    (RAW / "pool_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log.info("pool: %s", json.dumps(summary))
    if args.until == "pool":
        return

    # 4) reviews: new releases (B) first, then A by review count
    windows = quarter_windows(cfg["time"]["start"], cfg["time"]["end"])
    out_dir = RAW / "reviews"
    seed_from_pilot({p["appid"] for p in pool}, len(windows), out_dir, log)
    client = PoliteClient(min_interval=rl["steam_min_interval"], max_retries=rl["max_retries"])
    crawler = ReviewCrawler(client, out_dir, windows, rv["per_window_cap"], rv["num_per_page"],
                            rv["purchase_type"], "new", key, rv["old_backend_max_pages"])
    order = [p for p in pool if p["pool"] == "B"] + [p for p in pool if p["pool"] == "A"]
    t0, fetched = time.time(), 0
    for i, p in enumerate(order, 1):
        if all((p["appid"], w[0]) in crawler.done for w in windows):
            continue
        got = crawler.crawl_app(p["appid"])
        fetched += 1
        el = time.time() - t0
        eta_h = el / fetched * (len(order) - i) / 3600
        log.info("[%d/%d] %s app %d (%s): +%d | %.1f min elapsed, ETA %.1f h | %s",
                 i, len(order), p["pool"], p["appid"], p["name"], got, el / 60, eta_h,
                 client.stats)
    log.info("done: %d games crawled this run", fetched)


if __name__ == "__main__":
    main()
