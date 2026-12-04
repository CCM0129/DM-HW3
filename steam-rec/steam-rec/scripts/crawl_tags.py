"""Stage 4: SteamSpy tags for every pool game.  Usage: python -m scripts.crawl_tags"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from src.crawl.steamspy import fetch_tags

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "crawl_tags.log", encoding="utf-8")])
    pool = json.loads((ROOT / "data/raw/pool.json").read_text(encoding="utf-8"))
    fetch_tags([p["appid"] for p in pool], ROOT / "data/raw/steamspy_tags.jsonl")
