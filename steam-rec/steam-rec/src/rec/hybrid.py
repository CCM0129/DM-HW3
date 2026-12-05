"""Supplementary experiment A (decided 2026-12-05): learning-to-rank hybrid of KG and CF signals.

Motivation (test analysis of the frozen methods): the KG scorer and BPR-MF have the same
HR@10 (0.50) but hit different users (both 0.37, only one of them 0.27), so a learned
combination may beat both.

Features per (question, candidate); every model behind them is fitted on the data before
the question's profile cut (pseudo-questions: < 2025-01-01; valid/test: full history period).
  KG content   summed IDF per content relation of entities shared with liked history games,
               and the same for disliked games (as in the KG scorer)
  co_liked     item cosine (min_co 5) to liked games: sum, max, most recent liked game,
               playtime-weighted sum; sum over disliked games
  itemknn      item cosine (min_co 1): sum, max
  ease         EASE score from liked games
  bpr          BPR-MF user . item + bias
  cold         candidate has no history positives (CF features are missing -> NaN)
  user         number of liked / disliked history games
  context      (variant) log true positive reviews per quarter (Steam API counts) and
               log days since release at question time
Model: LightGBM LambdaRank, trained on pseudo-questions inside the history period.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .kg_index import KGIndex
from .kg_scorer import CONTENT_RELS, features as kg_features

KG_FEATS = [f"kg_{r}" for r in CONTENT_RELS] + ["kg_disliked"]
CF_FEATS = ["co_sum", "co_max", "co_recent", "co_playtime", "co_disliked",
            "knn_sum", "knn_max", "ease", "bpr", "cold"]
USER_FEATS = ["n_liked", "n_disliked"]
CTX_FEATS = ["log_pop", "log_age_days"]
VARIANTS = {
    "full": KG_FEATS + CF_FEATS + USER_FEATS,
    "full_ctx": KG_FEATS + CF_FEATS + USER_FEATS + CTX_FEATS,
    "cf_only": CF_FEATS + USER_FEATS,            # ablation: no KG content features
}
ALL_FEATS = KG_FEATS + CF_FEATS + USER_FEATS + CTX_FEATS


def cosine_matrix(pos: pd.DataFrame, ix: dict[int, int], min_co: int) -> np.ndarray:
    """Dense item cosine over users with >= 2 positives; entries with < min_co co-likes = 0."""
    import scipy.sparse as sp
    pos = pos[["author_steamid", "appid"]].drop_duplicates()
    pos = pos[pos.groupby("author_steamid")["appid"].transform("size") >= 2]
    users = {u: i for i, u in enumerate(pos["author_steamid"].unique())}
    X = sp.csr_matrix((np.ones(len(pos), dtype=np.float32),
                       (pos["author_steamid"].map(users).to_numpy(), pos["appid"].map(ix).to_numpy())),
                      shape=(len(users), len(ix)))
    C = (X.T @ X).toarray().astype(np.float64)
    deg = np.diag(C).copy()
    np.fill_diagonal(C, 0)
    cos = C / np.sqrt(np.outer(deg, deg) + 1e-9)
    cos[C < min_co] = 0
    return cos


class FeatureBuilder:
    """All CF models as dense arrays over the game index `ix` (games.csv order)."""

    def __init__(self, kg: KGIndex, ix: dict[int, int], co5: np.ndarray, knn: np.ndarray,
                 ease_B: np.ndarray, bpr: dict, warm: np.ndarray, playtime: dict,
                 log_pop: np.ndarray, release_ts: np.ndarray):
        self.kg, self.ix = kg, ix
        self.co5, self.knn, self.ease_B = co5, knn, ease_B
        self.bpr = bpr                       # {"users": {steamid: row}, "U", "V", "b"} over ix
        self.warm = warm                     # bool per game: has history positives
        self.playtime = playtime             # (steamid, appid) -> minutes
        self.log_pop, self.release_ts = log_pop, release_ts

    def matrix(self, q: dict, now_ts: int) -> np.ndarray:
        cands = np.array([self.ix[c] for c in q["candidates"]])
        liked_h = sorted((h for h in q["history"] if h["liked"]), key=lambda h: h["ts"])
        liked = np.array([self.ix[h["appid"]] for h in liked_h], dtype=int)
        dis = np.array([self.ix[h["appid"]] for h in q["history"] if not h["liked"]], dtype=int)
        n = len(cands)
        out = np.full((n, len(ALL_FEATS)), np.nan)
        col = {f: i for i, f in enumerate(ALL_FEATS)}
        kgf = kg_features(q, self.kg, {})              # co dict unused here: co columns ignored
        for j, r in enumerate(CONTENT_RELS):
            out[:, col[f"kg_{r}"]] = kgf[:, j]
        out[:, col["kg_disliked"]] = kgf[:, -2]
        warm = self.warm[cands]
        if len(liked):
            co = self.co5[np.ix_(cands, liked)]
            kn = self.knn[np.ix_(cands, liked)]
            pt = np.array([np.log1p(self.playtime.get((q["user"], h["appid"]), 0.0) / 60) for h in liked_h])
            out[:, col["co_sum"]] = co.sum(1)
            out[:, col["co_max"]] = co.max(1)
            out[:, col["co_recent"]] = co[:, -1]
            out[:, col["co_playtime"]] = co @ pt
            out[:, col["knn_sum"]] = kn.sum(1)
            out[:, col["knn_max"]] = kn.max(1)
            out[:, col["ease"]] = self.ease_B[liked][:, cands].sum(0)
        else:
            for f in ("co_sum", "co_max", "co_recent", "co_playtime", "knn_sum", "knn_max", "ease"):
                out[:, col[f]] = 0.0
        out[:, col["co_disliked"]] = self.co5[np.ix_(cands, dis)].sum(1) if len(dis) else 0.0
        u = self.bpr["users"].get(q["user"])
        if u is not None:
            out[:, col["bpr"]] = self.bpr["V"][cands] @ self.bpr["U"][u] + self.bpr["b"][cands]
        for f in ("co_sum", "co_max", "co_recent", "co_playtime", "co_disliked", "knn_sum", "knn_max",
                  "ease", "bpr"):
            out[~warm, col[f]] = np.nan                # unknown, not zero, for cold games
        out[:, col["cold"]] = (~warm).astype(float)
        out[:, col["n_liked"]] = len(liked)
        out[:, col["n_disliked"]] = len(dis)
        out[:, col["log_pop"]] = self.log_pop[cands]
        out[:, col["log_age_days"]] = np.log1p(np.maximum(now_ts - self.release_ts[cands], 0) / 86400)
        return out
