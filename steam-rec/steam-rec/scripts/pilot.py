"""Stage 1 pilot: crawl reviews for a random sample of games and measure user overlap.

Usage (from the repo root):
    python -m scripts.pilot                      # full pilot (100 games)
    python -m scripts.pilot --probe-only         # just check which review API works
    python -m scripts.pilot --n-games 20         # smaller test run

Resumable: re-run the same command after an interruption.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import time
from pathlib import Path

import yaml

from src.analysis.pilot_stats import compute, load_reviews, project_full_crawl, to_markdown
from src.crawl.client import PoliteClient
from src.crawl.reviews import ReviewCrawler, probe_backend, quarter_windows
from src.crawl.steamspy import fetch_all_pages

ROOT = Path(__file__).resolve().parents[1]


def load_env(path: Path) -> None:
    """Minimal .env loader (avoids an extra dependency)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs/crawl.yaml"))
    ap.add_argument("--n-games", type=int, default=None)
    ap.add_argument("--backend", choices=["auto", "new", "old"], default=None)
    ap.add_argument("--probe-only", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "pilot.log", encoding="utf-8")])
    log = logging.getLogger("pilot")
    load_env(ROOT / ".env")
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    key = os.environ.get("STEAM_API_KEY") or None

    rl, rv, pc = cfg["rate_limit"], cfg["reviews"], cfg["pilot"]
    client = PoliteClient(min_interval=rl["steam_min_interval"], max_retries=rl["max_retries"])

    # 1) which review backend works?
    backend = args.backend or rv["backend"]
    if backend == "auto":
        backend = probe_backend(client, key)
    log.info("review backend = %s", backend)
    if args.probe_only:
        return

    # 2) candidate pool from SteamSpy, ranked by review count (positive + negative)
    apps = fetch_all_pages(cfg["pool"]["steamspy_pages"], ROOT / "data/raw/steamspy_all.json",
                           interval=rl["steamspy_all_interval"])
    n_rev = lambda a: int(a.get("positive") or 0) + int(a.get("negative") or 0)
    ranked = sorted(apps, key=n_rev, reverse=True)
    pool = [int(a["appid"]) for a in ranked if n_rev(a) >= cfg["pool"]["main_pool_min_reviews"]]
    n = args.n_games or pc["n_games"]
    rng = random.Random(pc["seed"])
    sample = sorted(rng.sample(pool, min(n, len(pool))))
    out_dir = ROOT / "data/raw/reviews_pilot"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_sample.json").write_text(json.dumps(sample))
    log.info("pilot sample: %d games from a pool of %d (>= %d reviews)", len(sample), len(pool),
             cfg["pool"]["main_pool_min_reviews"])

    # 3) crawl
    windows = quarter_windows(cfg["time"]["start"], cfg["time"]["end"])
    crawler = ReviewCrawler(client, out_dir, windows, rv["per_window_cap"], rv["num_per_page"],
                            rv["purchase_type"], backend, key, rv["old_backend_max_pages"])
    t0 = time.time()
    for i, appid in enumerate(sample, 1):
        got = crawler.crawl_app(appid)
        log.info("[%d/%d] app %d: +%d reviews | client stats %s",
                 i, len(sample), appid, got, client.stats)
    elapsed = time.time() - t0

    # 4) stats
    df = load_reviews(out_dir, sample)
    stats = compute(df, cfg["split"], pc["thresholds"])
    stats["crawl"] = {"backend": backend, "elapsed_min_this_run": round(elapsed / 60, 1),
                      **client.stats,
                      **project_full_crawl(stats, len(sample),
                                           len(pool) + 400, elapsed)}
    (ROOT / "pilot_stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False))
    (ROOT / "pilot_stats.md").write_text(to_markdown(stats), encoding="utf-8")
    print(to_markdown(stats))


if __name__ == "__main__":
    main()
