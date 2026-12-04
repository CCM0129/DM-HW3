"""Stage 6 baselines (decided 2026-12-04, Plan P).

B1 MostPop: candidates ranked by TRUE number of positive reviews in the history quarters
   (data/raw/review_counts.jsonl, API query_summary.total_positive) -- not the capped crawl.
B2 BPR-MF: matrix factorisation with the BPR loss on history-period positive reviews of all
   users; uniform negative sampling; item bias. Items without history positives (the
   cold-start games) have no embedding and are ranked last; question users without any
   history positive fall back to MostPop order.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd


def true_positive_counts(path: Path) -> dict[int, int]:
    pop: dict[int, int] = defaultdict(int)
    with path.open(encoding="utf-8") as f:
        for r in map(json.loads, f):
            pop[r["appid"]] += r["positive"] or 0
    return dict(pop)


def mostpop_ranking(q: dict, pop: dict[int, int]) -> list[int]:
    return sorted(q["candidates"], key=lambda a: -pop.get(a, 0))


class BPRMF:
    def __init__(self, pos: pd.DataFrame, dim: int = 64, seed: int = 42):
        import torch
        pos = pos[["author_steamid", "appid"]].drop_duplicates()
        self.users = {u: i for i, u in enumerate(pos["author_steamid"].unique())}
        self.items = {a: i for i, a in enumerate(sorted(pos["appid"].unique()))}
        self.u = torch.tensor(pos["author_steamid"].map(self.users).to_numpy())
        self.i = torch.tensor(pos["appid"].map(self.items).to_numpy())
        torch.manual_seed(seed)
        self.gen = torch.Generator().manual_seed(seed)
        self.U = torch.nn.Embedding(len(self.users), dim, sparse=True)
        self.V = torch.nn.Embedding(len(self.items), dim, sparse=True)
        self.b = torch.nn.Embedding(len(self.items), 1, sparse=True)
        for e in (self.U, self.V):
            torch.nn.init.normal_(e.weight, std=0.01)
        torch.nn.init.zeros_(self.b.weight)

    def fit_epoch(self, opt, reg: float, batch: int = 8192) -> float:
        import torch
        n = len(self.u)
        perm = torch.randperm(n, generator=self.gen)
        tot = 0.0
        for s in range(0, n, batch):
            idx = perm[s:s + batch]
            u, i = self.u[idx], self.i[idx]
            j = torch.randint(0, len(self.items), (len(idx),), generator=self.gen)
            eu, ei, ej = self.U(u), self.V(i), self.V(j)
            x = (eu * (ei - ej)).sum(1) + (self.b(i) - self.b(j)).squeeze(1)
            loss = -torch.nn.functional.logsigmoid(x).mean() + reg * (
                eu.pow(2).sum(1) + ei.pow(2).sum(1) + ej.pow(2).sum(1)).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot += float(loss) * len(idx)
        return tot / n

    def optimizer(self, lr: float):
        import torch
        return torch.optim.SparseAdam(list(self.U.parameters()) + list(self.V.parameters())
                                      + list(self.b.parameters()), lr=lr)

    def ranking(self, q: dict, pop: dict[int, int]) -> list[int]:
        import torch
        ui = self.users.get(q["user"])
        if ui is None:
            return mostpop_ranking(q, pop)
        with torch.no_grad():
            uvec = self.U.weight[ui]
            s = {}
            for a in q["candidates"]:
                ii = self.items.get(a)
                s[a] = float(uvec @ self.V.weight[ii] + self.b.weight[ii, 0]) if ii is not None else -1e9
        return sorted(q["candidates"], key=lambda a: -s[a])
