"""Pilot statistics: is there enough user overlap for the full crawl?"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.crawl.reviews import to_ts


def load_reviews(review_dir: Path, appids: list[int] | None = None) -> pd.DataFrame:
    rows = []
    files = [review_dir / f"{a}.jsonl" for a in appids] if appids else sorted(review_dir.glob("[0-9]*.jsonl"))
    for p in files:
        if not p.exists():
            continue
        with p.open(encoding="utf-8") as f:
            rows.extend(json.loads(l) for l in f if l.strip())
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.drop_duplicates("recommendationid")


def compute(df: pd.DataFrame, split: dict, thresholds: list[int]) -> dict:
    h_end, v_end = to_ts(split["history_end"]), to_ts(split["valid_end"])
    ts = df["timestamp_created"]
    df = df.assign(period=pd.cut(ts, [-1, h_end - 1, v_end - 1, 2**62],
                                 labels=["history", "valid", "test"]))
    per_user = df.groupby("author_steamid").size()
    out = {
        "n_reviews": int(len(df)),
        "n_games_with_reviews": int(df["appid"].nunique()),
        "n_users": int(per_user.size),
        "reviews_per_game_median": float(df.groupby("appid").size().median()),
        "positive_rate": round(float(df["voted_up"].mean()), 3),
        "share_received_for_free": round(float(df["received_for_free"].fillna(False).mean()), 3),
        "share_refunded": round(float(df["refunded"].fillna(False).mean()), 3)
        if "refunded" in df else None,
        "reviews_by_period": {str(k): int(v) for k, v in df["period"].value_counts().items()},
        "user_review_count_dist": {f">={k}": int((per_user >= k).sum()) for k in [1, 2, 3, 5, 10]},
        "thresholds": {},
    }
    pos = df[df["voted_up"] == True]  # noqa: E712
    hist_pos = set(pos.loc[pos["period"] == "history", "author_steamid"])
    test_pos = set(pos.loc[pos["period"] == "test", "author_steamid"])
    valid_pos = set(pos.loc[pos["period"] == "valid", "author_steamid"])
    for k in thresholds:
        users = set(per_user[per_user >= k].index)
        out["thresholds"][k] = {
            "users": len(users),
            # minimal requirement for a test question: >=1 liked game in history AND >=1 in test
            "eligible_test_users": len(users & hist_pos & test_pos),
            "eligible_valid_users": len(users & hist_pos & valid_pos),
        }
    return out


def project_full_crawl(pilot_stats: dict, n_games_pilot: int, n_games_full: int,
                       elapsed_s: float) -> dict:
    """Linear projection of crawl time. User overlap grows faster than linearly with
    pool size, so eligible-user numbers from the pilot are a LOWER bound."""
    per_game = elapsed_s / max(n_games_pilot, 1)
    return {
        "sec_per_game": round(per_game, 1),
        "projected_hours_full": round(per_game * n_games_full / 3600, 1),
        "note": "eligible users in the full pool will be much higher than the pilot "
                "(overlap grows super-linearly with the number of games)",
    }


def to_markdown(s: dict) -> str:
    lines = ["# Pilot statistics", ""]
    for k in ["n_reviews", "n_games_with_reviews", "n_users", "reviews_per_game_median",
              "positive_rate", "share_received_for_free", "share_refunded"]:
        lines.append(f"- **{k}**: {s.get(k)}")
    lines += ["", "## Reviews by period", ""]
    lines += [f"- {k}: {v}" for k, v in s["reviews_by_period"].items()]
    lines += ["", "## Users by number of reviews in the pilot pool", ""]
    lines += [f"- {k}: {v}" for k, v in s["user_review_count_dist"].items()]
    lines += ["", "## Thresholds", "", "| min reviews | users | eligible valid users | eligible test users |",
              "|---|---|---|---|"]
    for k, v in s["thresholds"].items():
        lines.append(f"| {k} | {v['users']} | {v['eligible_valid_users']} | {v['eligible_test_users']} |")
    if "crawl" in s:
        lines += ["", "## Crawl", ""] + [f"- **{k}**: {v}" for k, v in s["crawl"].items()]
    return "\n".join(lines) + "\n"
