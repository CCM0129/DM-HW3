"""Ranking metrics for 1-target questions.

Every method outputs a full ranking of the 50 candidates. For the LLM methods this is
the LLM's top-10 followed by the remaining candidates in the fixed (random) candidate
order, so MRR beyond rank 10 reflects a random tail, identical across LLM methods.
"""
from __future__ import annotations

import math

import numpy as np


def rank_of(target: int, ranking: list[int]) -> int:
    return ranking.index(target) + 1


def metrics_for_rank(rank: int, k: int = 10) -> dict[str, float]:
    return {f"HR@{k}": float(rank <= k),
            f"NDCG@{k}": 1.0 / math.log2(rank + 1) if rank <= k else 0.0,
            "MRR": 1.0 / rank}


def summarize(ranks: list[int], k: int = 10, n_boot: int = 1000, seed: int = 0) -> dict:
    """Mean of each metric + 95% bootstrap CI over users."""
    per = [metrics_for_rank(r, k) for r in ranks]
    rng = np.random.default_rng(seed)
    out = {"n": len(ranks)}
    for m in per[0]:
        v = np.array([p[m] for p in per])
        boots = v[rng.integers(0, len(v), size=(n_boot, len(v)))].mean(axis=1)
        out[m] = {"mean": round(float(v.mean()), 4),
                  "ci95": [round(float(np.percentile(boots, 2.5)), 4),
                           round(float(np.percentile(boots, 97.5)), 4)]}
    return out


def complete_ranking(top: list[int], candidates: list[int]) -> list[int]:
    """Top list (deduplicated, valid ids only) + the rest in candidate order."""
    seen, out = set(), []
    for a in top:
        if a in candidates and a not in seen:
            seen.add(a)
            out.append(a)
    return out + [a for a in candidates if a not in seen]
