"""Stage 3: build the shared evaluation questions.

Usage (from the repo root, after scripts.clean and scripts.crawl_coldstart):
    python -m scripts.build_questions
Outputs: data/processed/questions/{valid,test,coldstart}.jsonl + questions_stats.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.data.clean import assign_period, load_raw
from src.eval.questions import (SET_INDEX, build_questions, eligible_users, first_liked,
                                question_stats, sample_users)

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"


def load_coldstart_reviews(cold_ids: set[int], split: dict) -> pd.DataFrame:
    """Uncapped cold-start crawl, cleaned with the same Stage 2 rules."""
    raw = load_raw(ROOT / "data/raw/reviews_coldstart", cold_ids)
    raw = raw.drop_duplicates("recommendationid")
    bad = raw["received_for_free"].fillna(False).astype(bool) | raw["refunded"].fillna(False).astype(bool)
    df = raw[~bad].copy()
    df["label"] = df["voted_up"].astype(bool).astype(int)
    df["period"] = assign_period(df["timestamp_created"], split)
    df["author_steamid"] = df["author_steamid"].astype(str)
    df["recommendationid"] = df["recommendationid"].astype(str)
    return df[["recommendationid", "author_steamid", "appid", "timestamp_created", "period", "label"]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="build only these sets (others untouched)")
    args = ap.parse_args()
    crawl_cfg = yaml.safe_load(open(ROOT / "configs/crawl.yaml", encoding="utf-8"))
    cfg = yaml.safe_load(open(ROOT / "configs/eval.yaml", encoding="utf-8"))
    inter = pd.read_csv(PROC / "interactions.csv.gz",
                        dtype={"author_steamid": str, "recommendationid": str})
    games = pd.read_csv(PROC / "games.csv")
    cold_ids = set(games.loc[games["cold_start"], "appid"])
    cold = load_coldstart_reviews(cold_ids, crawl_cfg["split"])

    # every known interaction (capped crawl + uncapped cold-start crawl), for negative exclusion
    cols = ["recommendationid", "author_steamid", "appid", "timestamp_created", "period", "label"]
    all_inter = pd.concat([inter[cols], cold[cols]]).drop_duplicates("recommendationid")
    elig = eligible_users(inter, cfg["min_history_reviews"])

    out_dir = PROC / "questions"
    out_dir.mkdir(parents=True, exist_ok=True)
    stats = {"n_eligible_users": len(elig)}
    if args.only:
        old = out_dir / "questions_stats.json"
        if old.exists():
            stats = {**json.loads(old.read_text()), **stats}
    for name, sc in cfg["sets"].items():
        if args.only and name not in args.only:
            continue
        rng = np.random.default_rng([cfg["seed"], SET_INDEX[name]])
        if name.startswith("coldstart"):
            src = all_inter[all_inter["appid"].isin(cold_ids)]
        else:
            src = inter
        src = src[(src["period"] == sc["period"]) & src["author_steamid"].isin(elig)]
        targets = first_liked(src)
        stats[f"{name}_available_users"] = int(len(targets))
        targets = sample_users(targets, sc["n_users"], rng)
        qs = build_questions(targets, all_inter, games, cfg["n_negatives"], rng, name)
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for q in qs:
                f.write(json.dumps(q) + "\n")
        stats[name] = question_stats(qs, games)
        print(name, json.dumps(stats[name]))
    (out_dir / "questions_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in stats.items() if not isinstance(v, dict)}, indent=2))


if __name__ == "__main__":
    main()
