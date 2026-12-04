"""Stage 2: build data/processed/interactions.csv.gz from the raw review crawl.

Usage (from the repo root):
    python -m scripts.clean                                   # full crawl (data/raw/reviews)
    python -m scripts.clean --reviews data/raw/reviews_pilot --out data/processed/pilot
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from src.data.clean import clean, load_raw

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs/crawl.yaml"))
    ap.add_argument("--reviews", default=str(ROOT / "data/raw/reviews"))
    ap.add_argument("--pool", default=str(ROOT / "data/raw/pool.json"))
    ap.add_argument("--out", default=str(ROOT / "data/processed"))
    args = ap.parse_args()

    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    pool = json.loads(Path(args.pool).read_text(encoding="utf-8"))
    raw = load_raw(Path(args.reviews), {p["appid"] for p in pool})
    df, games, stats = clean(raw, pool, cfg["split"], cfg["slices"]["cold_start_max_history"])

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "interactions.csv.gz", index=False)
    games.to_csv(out / "games.csv", index=False)
    (out / "clean_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
