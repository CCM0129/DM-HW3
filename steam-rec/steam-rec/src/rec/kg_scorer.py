"""Plan P main ranker (decided 2026-12-04): weighted KG scoring over content + collaborative
relations; the LLM only writes explanations from the top paths.

Why: on valid, (i) 8B-LLM reranking never beat plain KG scoring (B5); (ii) tags carry most
of the content signal while Steam genre/mode are noise, so plain IDF is a poor path weight;
(iii) item co-occurrence (CF) is the strongest single signal and complements content.

KG additions
- co_liked_with (game -- game): item-item cosine over HISTORY-period positive reviews of
  users with >= 2 positives; each game keeps its top-N neighbours with >= min_co
  co-likes (symmetrised). Cold-start games have no such edges -> content paths only.

Scoring
- Feature per (user, candidate): for each of the 10 content relations, summed IDF of the
  candidate's entities of that relation shared with the user's LIKED history games; the
  summed co_liked cosine to liked games; and the same two signals for DISLIKED games.
- Weights: logistic regression fitted on pseudo-questions built INSIDE the history period
  (profile < 2025-01-01, target = first liked review in [2025-01-01, 2025-07-01), 49 uniform
  negatives), with co_liked edges rebuilt from the pre-2025 part only. No valid/test data.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.stats import rankdata

from .kg_index import REL_NAME, KGIndex

CONTENT_RELS = list(REL_NAME)
FEATURES = CONTENT_RELS + ["co_liked", "disliked_content", "disliked_co_liked"]


def build_co_liked(pos: pd.DataFrame, top_n: int = 20, min_co: int = 5) -> dict[int, dict[int, float]]:
    """pos: positive reviews (author_steamid, appid). Returns symmetric {game: {game: cosine}}."""
    pos = pos[["author_steamid", "appid"]].drop_duplicates()
    pos = pos[pos.groupby("author_steamid")["appid"].transform("size") >= 2]
    items = np.array(sorted(pos["appid"].unique()))
    ix = {a: i for i, a in enumerate(items)}
    users = {u: i for i, u in enumerate(pos["author_steamid"].unique())}
    X = sp.csr_matrix((np.ones(len(pos), dtype=np.float32),
                       (pos["author_steamid"].map(users).to_numpy(), pos["appid"].map(ix).to_numpy())),
                      shape=(len(users), len(items)))
    C = (X.T @ X).toarray()
    deg = np.diag(C).copy()
    np.fill_diagonal(C, 0)
    cos = C / np.sqrt(np.outer(deg, deg) + 1e-9)
    cos[C < min_co] = 0
    out: dict[int, dict[int, float]] = defaultdict(dict)
    for i in range(len(items)):
        top = np.argsort(-cos[i])[:top_n]
        for j in top:
            if cos[i, j] > 0:
                a, b, w = int(items[i]), int(items[j]), float(cos[i, j])
                out[a][b] = w
                out[b][a] = w
    return dict(out)


def features(q: dict, kg: KGIndex, co: dict[int, dict[int, float]],
             liked_w: dict[int, float] | None = None) -> np.ndarray:
    """[n_candidates, len(FEATURES)] for one question. liked_w: optional weight per liked
    history game (mean 1 over the user's liked games); an entity shared with several liked
    games takes the largest weight. None = all weights 1 (the main method)."""
    liked = [h["appid"] for h in q["history"] if h["liked"]]
    disliked = [h["appid"] for h in q["history"] if not h["liked"]]
    lw = liked_w or {}
    ew: dict = {}
    for a in liked:
        for e in kg.facts.get(a, {}):
            ew[e] = max(ew.get(e, 0.0), lw.get(a, 1.0))
    de = set().union(*(kg.facts.get(a, {}).keys() for a in disliked)) if disliked else set()
    ri = {r: i for i, r in enumerate(CONTENT_RELS)}
    out = np.zeros((len(q["candidates"]), len(FEATURES)))
    for k, c in enumerate(q["candidates"]):
        cf = kg.facts.get(c, {})
        for e in cf.keys() & ew.keys():
            out[k, ri[cf[e][0]]] += kg.idf[e] * ew[e]
        nb = co.get(c, {})
        out[k, -3] = sum(nb.get(a, 0.0) * lw.get(a, 1.0) for a in liked)
        out[k, -2] = sum(kg.idf[e] for e in cf.keys() & de)
        out[k, -1] = sum(nb.get(a, 0.0) for a in disliked)
    return out


class KGScorer:
    """score = w . features. Games WITHOUT any co_liked_with edge (cold-start / no history
    positives) cannot be scored on the same scale (their co_liked feature is unknown, not 0),
    so they are placed by content (decided 2026-12-04, parameter-free): an edge-less game whose
    content score is at percentile p among the question's candidates gets the p-quantile of the
    warm candidates' full scores. Warm candidates keep their exact order."""

    def __init__(self, kg: KGIndex, co: dict[int, dict[int, float]], weights: dict[str, float],
                 cold_placement: bool = True, liked_weight=None):
        self.kg, self.co = kg, co
        self.liked_weight = liked_weight      # optional q -> {appid: weight} (history weighting)
        self.w = np.array([weights.get(f, 0.0) for f in FEATURES])
        self.wc = np.array([0.0 if f in ("co_liked", "disliked_co_liked") else w
                            for f, w in zip(FEATURES, self.w)])
        self.cold_placement = cold_placement

    def scores(self, q: dict) -> dict[int, float]:
        X = features(q, self.kg, self.co, self.liked_weight(q) if self.liked_weight else None)
        s = X @ self.w
        edgeless = np.array([c not in self.co for c in q["candidates"]])
        if self.cold_placement and edgeless.any() and (~edgeless).any() and self.w[FEATURES.index("co_liked")]:
            c = X @ self.wc
            pct = (rankdata(c) - 1) / max(len(c) - 1, 1)
            s = s.copy()
            s[edgeless] = np.quantile(s[~edgeless], pct[edgeless])
        return dict(zip(q["candidates"], s))

    def ranking(self, q: dict) -> list[int]:
        s = self.scores(q)
        return sorted(q["candidates"], key=lambda a: -s[a])       # stable: ties keep fixed order

    def top_paths(self, cand: int, q: dict, k: int = 3) -> list[dict]:
        """Paths ranked by their contribution to the score (weight x IDF or x cosine)."""
        hist = [{"appid": h["appid"], "liked": h["liked"]} for h in q["history"]]
        wi = dict(zip(FEATURES, self.w))
        paths = []
        for g in self.kg.shared_paths(cand, hist):
            if g["liked"]:
                paths.append({**g, "kind": "content", "contrib": wi[g["relation"]] * g["idf"]})
        nb = self.co.get(cand, {})
        for h in q["history"]:
            if h["liked"] and h["appid"] in nb:
                paths.append({"kind": "co_liked", "relation": "co_liked_with",
                              "label": self.kg.name(h["appid"]), "liked": [self.kg.name(h["appid"])],
                              "disliked": [], "contrib": wi["co_liked"] * nb[h["appid"]],
                              "cosine": nb[h["appid"]]})
        return sorted(paths, key=lambda p: -p["contrib"])[:k]


def history_weighter(playtime: dict[tuple[str, int], float], mode: str, gamma: float = 0.7):
    """Weights for liked history games, normalised to mean 1 per user.
    playtime: (steamid, appid) -> minutes played at review time (history period).
    mode: 'playtime' = log1p(hours); 'recency' = gamma ** (number of later liked games);
    'both' = product."""
    def f(q: dict) -> dict[int, float]:
        liked = [h for h in q["history"] if h["liked"]]
        if not liked:
            return {}
        n = len(liked)
        w = np.ones(n)
        if mode in ("playtime", "both"):
            w *= np.array([np.log1p(playtime.get((q["user"], h["appid"]), 0.0) / 60) + 0.1 for h in liked])
        if mode in ("recency", "both"):
            order = np.argsort(np.argsort([h["ts"] for h in liked]))      # 0 = oldest
            w *= gamma ** (n - 1 - order)
        w = w / w.mean()
        return {h["appid"]: float(x) for h, x in zip(liked, w)}
    return f
