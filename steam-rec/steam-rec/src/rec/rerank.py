"""Two-stage ranking for the LLM methods (decided 2026-12-04 after the single-stage sweep).

Stage 1: B5 KG-overlap ranks all 50 candidates; its top `shortlist` (20) go to the LLM.
Stage 2: each LLM method (B3 names / B4 text / KG) reranks the SAME shortlist, shown in
`n_orders` (3) seeded random orders -- identical across methods -- to average out position
bias. Each order's top-10 gets Borda points (10 for 1st ... 1 for 10th); points are summed
over orders. Final ranking = shortlist sorted by points (ties: B5 order), then the other
candidates in B5 order. Only the knowledge block in the prompt differs between methods.

shortlist = 0 reproduces the single-stage setup (all 50 candidates in the fixed Stage 3
order, one order, ties in that order).
"""
from __future__ import annotations

import zlib

import numpy as np

from .kg_index import KGIndex
from .prompts import kg_overlap_scores


def b5_ranking(q: dict, kg: KGIndex) -> list[int]:
    """B5 order of all candidates (stable: ties keep the fixed candidate order)."""
    s = kg_overlap_scores(q, kg)
    return sorted(q["candidates"], key=lambda a: -s[a])


def first_stage(q: dict, kg: KGIndex, shortlist: int) -> tuple[list[int], list[int]]:
    """(base order of all candidates, shortlist). shortlist = 0 -> no first stage."""
    if not shortlist:
        return list(q["candidates"]), list(q["candidates"])
    base = b5_ranking(q, kg)
    return base, base[:shortlist]


def shown_orders(qid: str, items: list[int], n_orders: int, seed: int,
                 shuffle: bool = True) -> list[list[int]]:
    """Seeded random permutations of `items`, the same for every method."""
    if not shuffle:
        return [list(items)]
    out = []
    for o in range(n_orders):
        rng = np.random.default_rng([seed, zlib.crc32(qid.encode()), o])
        out.append([items[i] for i in rng.permutation(len(items))])
    return out


def borda(tops: list[list[int]], base: list[int], top_n: int = 10) -> list[int]:
    """Sum Borda points of each order's top list; ties and the tail follow `base`."""
    pts = {a: 0 for a in base}
    for top in tops:
        for i, a in enumerate(top[:top_n]):
            pts[a] += top_n - i
    pos = {a: i for i, a in enumerate(base)}
    return sorted(base, key=lambda a: (-pts[a], pos[a]))
