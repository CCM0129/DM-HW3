"""Stage 2: cleaning and interaction definition (decided 2026-12-03).

Rules
-----
1. Deduplicate by `recommendationid` (resumed crawls may write a window twice).
2. Keep only games in the final pool (data/raw/pool.json, pools A and B).
3. Drop reviews with `received_for_free` or `refunded` (~2.4% in the pilot):
   free keys are biased, refunded games were not really played.
4. Interaction label: `voted_up` -> liked (1) / disliked (0).
   Positives are the only prediction targets; negatives stay in the user history
   (shown to the LLM as "disliked").
5. No item k-core: low-interaction games ARE the cold-start / long-tail slices.
   No playtime filter (only its distribution is reported).
6. User eligibility (a question for period P in {valid, test}):
   >= 2 reviews (liked or disliked) in history AND >= 1 liked review in P.
   (2 history + 1 target = the ">= 3 reviews" threshold; counted on history only,
   so no future information decides who is in the study.)

Review text is not kept here (it is large and not needed for ranking); it stays in
data/raw/reviews/*.jsonl.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.crawl.reviews import to_ts

COLS = ["recommendationid", "appid", "author_steamid", "timestamp_created", "voted_up",
        "received_for_free", "refunded", "steam_purchase", "language",
        "author_playtime_at_review", "author_playtime_forever"]


def load_raw(review_dir: Path, appids: set[int] | None = None) -> pd.DataFrame:
    frames = []
    for p in sorted(review_dir.glob("[0-9]*.jsonl")):
        if appids is not None and int(p.stem) not in appids:
            continue
        with p.open(encoding="utf-8") as f:
            rows = [{c: r.get(c) for c in COLS} for r in map(json.loads, f) if r]
        if rows:
            frames.append(pd.DataFrame(rows, columns=COLS))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)


def assign_period(ts: pd.Series, split: dict) -> pd.Series:
    h_end, v_end = to_ts(split["history_end"]), to_ts(split["valid_end"])
    return pd.cut(ts, [-1, h_end - 1, v_end - 1, 2**62],
                  labels=["history", "valid", "test"]).astype(str)


def clean(raw: pd.DataFrame, pool: list[dict], split: dict) -> tuple[pd.DataFrame, dict]:
    stats: dict = {"raw_reviews": int(len(raw))}
    df = raw.drop_duplicates("recommendationid")
    stats["after_dedup"] = int(len(df))

    pool_label = {p["appid"]: p["pool"] for p in pool}
    df = df[df["appid"].isin(pool_label)]
    stats["after_pool_filter"] = int(len(df))

    free = df["received_for_free"].fillna(False).astype(bool)
    refunded = df["refunded"].fillna(False).astype(bool)
    stats["dropped_received_for_free"] = int(free.sum())
    stats["dropped_refunded"] = int((refunded & ~free).sum())
    df = df[~free & ~refunded].copy()

    df["label"] = df["voted_up"].astype(bool).astype(int)
    df["period"] = assign_period(df["timestamp_created"], split)
    df["pool"] = df["appid"].map(pool_label)
    df = df.sort_values(["author_steamid", "timestamp_created"]).reset_index(drop=True)
    out = df[["recommendationid", "author_steamid", "appid", "pool", "timestamp_created",
              "period", "label", "author_playtime_at_review", "language"]]

    stats["clean_reviews"] = int(len(out))
    stats["positive_rate"] = round(float(out["label"].mean()), 3)
    stats["reviews_by_period"] = out["period"].value_counts().to_dict()
    stats["n_users"] = int(out["author_steamid"].nunique())
    stats["n_games"] = int(out["appid"].nunique())
    pt = out["author_playtime_at_review"].dropna() / 60
    stats["playtime_at_review_hours_quantiles"] = {
        f"p{int(q * 100)}": round(float(pt.quantile(q)), 1) for q in [0.1, 0.25, 0.5, 0.75, 0.9]}
    stats["eligible_users"] = eligible_users(out)
    return out, stats


def eligible_users(df: pd.DataFrame) -> dict:
    hist_n = df[df["period"] == "history"].groupby("author_steamid").size()
    has_hist = set(hist_n[hist_n >= 2].index)
    res = {"history_ge2": len(has_hist)}
    for p in ["valid", "test"]:
        liked = set(df.loc[(df["period"] == p) & (df["label"] == 1), "author_steamid"])
        res[p] = len(has_hist & liked)
    return res
