"""Stage 3: evaluation questions (1 target + 49 negatives), shared by every method.

Decisions (2026-12-04)
----------------------
- Eligible user: >= 2 history reviews (liked or disliked).
- Question for period P: the user's FIRST liked review in P (earliest timestamp).
- User profile = history-period reviews only (same as KG / CF / popularity).
- Negatives: uniform over pool games the user never interacted with in ANY period
  (avoid false negatives), restricted to games released on/before the target date.
- valid: 500 users (tuning), test: 2,000 users (run once), coldstart: up to 2,000 users
  whose target is their first liked cold-start game in test, using the uncapped
  cold-start crawl. Reported separately from the main test set.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

SET_INDEX = {"valid": 0, "test": 1, "coldstart": 2, "coldstart_valid": 3}


def eligible_users(inter: pd.DataFrame, min_history: int) -> set[str]:
    n = inter[inter["period"] == "history"].groupby("author_steamid").size()
    return set(n[n >= min_history].index)


def first_liked(df: pd.DataFrame) -> pd.DataFrame:
    """One row per user: earliest liked review (ties broken by recommendationid)."""
    liked = df[df["label"] == 1].sort_values(["author_steamid", "timestamp_created",
                                              "recommendationid"])
    return liked.groupby("author_steamid", as_index=False).first()


def sample_users(targets: pd.DataFrame, n: int, rng: np.random.Generator) -> pd.DataFrame:
    targets = targets.sort_values("author_steamid").reset_index(drop=True)
    if len(targets) > n:
        idx = np.sort(rng.choice(len(targets), size=n, replace=False))
        targets = targets.iloc[idx].reset_index(drop=True)
    return targets


def build_questions(targets: pd.DataFrame, all_inter: pd.DataFrame, games: pd.DataFrame,
                    n_neg: int, rng: np.random.Generator, set_name: str) -> list[dict]:
    users = set(targets["author_steamid"])
    sub = all_inter[all_inter["author_steamid"].isin(users)]
    seen = sub.groupby("author_steamid")["appid"].agg(set).to_dict()
    hist = (sub[sub["period"] == "history"]
            .sort_values(["author_steamid", "timestamp_created"])
            .groupby("author_steamid")[["appid", "label", "timestamp_created"]]
            .apply(lambda d: d.to_dict("records")).to_dict())
    rel = games.set_index("appid")["release_date"].to_dict()
    all_games = np.array(sorted(games["appid"]))

    out = []
    for i, t in enumerate(targets.itertuples(index=False)):
        tdate = datetime.fromtimestamp(t.timestamp_created, tz=timezone.utc).date().isoformat()
        excl = seen[t.author_steamid] | {t.appid}
        pool = [a for a in all_games if a not in excl and rel[a] <= tdate]
        neg = rng.choice(pool, size=n_neg, replace=False).tolist()
        cands = [int(t.appid)] + [int(a) for a in neg]
        rng.shuffle(cands)
        out.append({"qid": f"{set_name}-{i:05d}", "user": t.author_steamid,
                    "target": int(t.appid), "target_ts": int(t.timestamp_created),
                    "candidates": cands,
                    "history": [{"appid": int(h["appid"]), "liked": int(h["label"]),
                                 "ts": int(h["timestamp_created"])}
                                for h in hist[t.author_steamid]]})
    return out


def question_stats(qs: list[dict], games: pd.DataFrame) -> dict:
    g = games.set_index("appid")
    hl = pd.Series([len(q["history"]) for q in qs])
    tgt = pd.Series([q["target"] for q in qs])
    return {"n_questions": len(qs),
            "history_len_quantiles": {f"p{int(p * 100)}": float(hl.quantile(p))
                                      for p in [0.25, 0.5, 0.75, 0.9]},
            "n_distinct_targets": int(tgt.nunique()),
            "share_cold_start_target": round(float(tgt.map(g["cold_start"]).mean()), 4),
            "target_pool_AB": tgt.map(g["pool"]).value_counts().to_dict()}
