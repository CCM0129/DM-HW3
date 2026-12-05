"""The ranker (Ours-H since 2026-12-05; first run: KG scorer) picks the top-10; the LLM writes one
reason per recommended game from the KG scorer's top paths.

Explanation-quality comparison (Stage 7), same top-10 and same LLM, only the knowledge
block differs (same idea as B3/B4/KG for ranking):
  kg     top-3 scoring paths per recommended game (content paths + co_liked_with paths to
         the user's liked games), i.e. the evidence the ranker actually used
  text   every history game and recommended game described by its own top-n facts plus
         its 3 strongest co_liked_with neighbours, flattened; n chosen per question so the
         prompt length matches the kg prompt (+-500 tokens)
  names  names only
"""
from __future__ import annotations

from typing import Callable

from .kg_index import REL_NAME, KGIndex
from .kg_scorer import KGScorer
from .prompts import _describe, _history_block, _name_list

SYSTEM = "You are a video game recommender for Steam users. You explain recommendations."
TASK = ("[Task] For each recommended game, write one short reason (at most 25 words) why this "
        "user may enjoy it, based only on the information above.\n"
        '[Format] A JSON list of exactly 10 items: [{"id": <game number>, "reason": "..."}]')


def _path_line(p: dict) -> str:
    if p["kind"] == "co_liked":
        return f"   co-liked: players who liked {p['label']} also liked this game"
    return f"   {REL_NAME[p['relation']]}: {p['label']} <- liked: {_name_list(p['liked'], 3)}"


def prompt_kg(q: dict, recs: list[int], scorer: KGScorer, k: int = 3) -> str:
    kg = scorer.kg
    lines = ["[Recommended games] Indented lines are knowledge-graph paths linking the game "
             "to the user's history (the evidence used to rank it)."]
    for i, a in enumerate(recs, 1):
        lines.append(f"#{i} {kg.name(a)}")
        paths = scorer.top_paths(a, q, k)
        lines += [_path_line(p) for p in paths] or ["   (no connection to the user's history)"]
    return "\n\n".join([_history_block(q, kg), "\n".join(lines), TASK])


def _co_text(a: int, scorer: KGScorer, n: int = 3) -> str:
    nb = sorted(scorer.co.get(a, {}).items(), key=lambda x: -x[1])[:n]
    return ("; often liked together with: " + ", ".join(scorer.kg.name(b) for b, _ in nb)) if nb else ""


def prompt_text(q: dict, recs: list[int], scorer: KGScorer, n_facts: int) -> str:
    kg = scorer.kg
    hist = ["[History games with metadata]"]
    for h in q["history"]:
        tag = "liked" if h["liked"] else "disliked"
        hist.append(f"- {kg.name(h['appid'])} ({tag}): {_describe(h['appid'], kg, n_facts)}{_co_text(h['appid'], scorer)}")
    rec = ["[Recommended games with metadata]"]
    for i, a in enumerate(recs, 1):
        rec.append(f"#{i} {kg.name(a)}: {_describe(a, kg, n_facts)}{_co_text(a, scorer)}")
    return "\n\n".join([_history_block(q, kg), "\n".join(hist), "\n".join(rec), TASK])


def prompt_text_matched(q: dict, recs: list[int], scorer: KGScorer, target: int,
                        count: Callable[[str], int], max_facts: int = 40) -> tuple[str, int]:
    best, lo, hi = None, 1, max_facts
    while lo <= hi:
        mid = (lo + hi) // 2
        p = prompt_text(q, recs, scorer, mid)
        n = count(p)
        if best is None or abs(n - target) < abs(best[2] - target):
            best = (p, mid, n)
        lo, hi = (mid + 1, hi) if n < target else (lo, mid - 1)
    return best[0], best[1]


def prompt_names(q: dict, recs: list[int], kg: KGIndex) -> str:
    lines = ["[Recommended games]"] + [f"#{i} {kg.name(a)}" for i, a in enumerate(recs, 1)]
    return "\n\n".join([_history_block(q, kg), "\n".join(lines), TASK])
