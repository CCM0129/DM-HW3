"""Stage 5: model input for the three LLM methods (decided 2026-12-04).

All three share the same template, user history list, candidate order (fixed random
order from Stage 3, numbered #1..#50), task text and output format. Only the knowledge
block differs:

  names (B3)  candidate names only
  text  (B4)  each history game and candidate described by its own most informative
              KG facts (IDF order), flattened into text; the number of facts per game is
              chosen per question so the prompt length matches the KG prompt (±500 tokens)
  kg   (Ours) for each candidate, its top-K 2-hop paths to the user's history
              (history game -> shared entity <- candidate), ranked by entity IDF;
              disliked history games are included and labeled; at most
              `names_per_path` history games are named per side (liked / disliked),
              the rest as "(+N more)" (keeps B4 length-matchable at K=5)
  kga  (Ours, final variant) kg + an "about:" line per candidate with its own top-K
              attributes (not already in its paths); B4 is then length-matched to kga

Output: JSON list of 10 {"id": candidate number, "reason": str}.
"""
from __future__ import annotations

from typing import Callable

from .kg_index import REL_NAME, KGIndex

SYSTEM = "You are a video game recommender for Steam users."

TASK = ("[Task] Pick the 10 candidates this user is most likely to enjoy next and rank them, "
        "best first. For each, give one short reason (at most 25 words) based only on the "
        "information above.\n"
        '[Format] A JSON list of exactly 10 items: [{"id": <candidate number>, "reason": "..."}]')


def _history_block(q: dict, kg: KGIndex) -> str:
    liked = [kg.name(h["appid"]) for h in q["history"] if h["liked"]]
    disliked = [kg.name(h["appid"]) for h in q["history"] if not h["liked"]]
    lines = ["[User history] Steam reviews written before July 2025",
             "Liked: " + ("; ".join(liked) if liked else "(none)")]
    if disliked:
        lines.append("Disliked: " + "; ".join(disliked))
    return "\n".join(lines)


def _describe(appid: int, kg: KGIndex, n_facts: int, exclude: set[str] = frozenset()) -> str:
    facts = [f for f in kg.ranked_facts(appid) if f[0] not in exclude][:n_facts]
    by_rel: dict[str, list[str]] = {}
    for _, rel, lab in facts:
        by_rel.setdefault(REL_NAME[rel], []).append(lab)
    return "; ".join(f"{r}: {', '.join(v)}" for r, v in by_rel.items())


def prompt_names(q: dict, kg: KGIndex) -> str:
    cands = [f"#{i} {kg.name(a)}" for i, a in enumerate(q["candidates"], 1)]
    return "\n\n".join([_history_block(q, kg), "[Candidates]\n" + "\n".join(cands), TASK])


def _name_list(names: list[str], cap: int | None) -> str:
    if not cap or len(names) <= cap:
        return ", ".join(names)
    return ", ".join(names[:cap]) + f" (+{len(names) - cap} more)"


def prompt_kg(q: dict, kg: KGIndex, k_paths: int, names_per_path: int | None = None,
              n_attr: int = 0) -> str:
    """n_attr > 0 (variant "kga"): each candidate also gets an "about:" line with its own
    top-n_attr attributes by IDF, excluding entities already shown in its paths."""
    hist = [{"appid": h["appid"], "liked": h["liked"]} for h in q["history"]]
    head = "[Candidates] "
    if n_attr:
        head += "\"about:\" lists the candidate's own most distinctive attributes. Each other "
    else:
        head += "Each "
    lines = [head + "indented line is a knowledge-graph path: "
             "<relation>: <entity> <- games in the user's history that share it."]
    for i, a in enumerate(q["candidates"], 1):
        lines.append(f"#{i} {kg.name(a)}")
        paths = kg.shared_paths(a, hist)[:k_paths]
        if n_attr:
            about = _describe(a, kg, n_attr, exclude={p["entity"] for p in paths})
            if about:
                lines.append(f"   about: {about}")
        if not paths:
            lines.append("   (no connection to the user's history)")
        for p in paths:
            src = []
            if p["liked"]:
                src.append("liked: " + _name_list(p["liked"], names_per_path))
            if p["disliked"]:
                src.append("disliked: " + _name_list(p["disliked"], names_per_path))
            lines.append(f"   {REL_NAME[p['relation']]}: {p['label']} <- {'; '.join(src)}")
    return "\n\n".join([_history_block(q, kg), "\n".join(lines), TASK])


def prompt_text(q: dict, kg: KGIndex, n_facts: int) -> str:
    hist = ["[History games with metadata]"]
    for h in q["history"]:
        tag = "liked" if h["liked"] else "disliked"
        hist.append(f"- {kg.name(h['appid'])} ({tag}): {_describe(h['appid'], kg, n_facts)}")
    cands = ["[Candidates with metadata]"]
    for i, a in enumerate(q["candidates"], 1):
        cands.append(f"#{i} {kg.name(a)}: {_describe(a, kg, n_facts)}")
    return "\n\n".join([_history_block(q, kg), "\n".join(hist), "\n".join(cands), TASK])


def prompt_text_matched(q: dict, kg: KGIndex, target_tokens: int,
                        count_tokens: Callable[[str], int], max_facts: int = 40) -> tuple[str, int]:
    """B4 prompt whose length is closest to `target_tokens` (the KG prompt's length).
    Same number of facts for every game in the prompt; returns (prompt, n_facts)."""
    best = None
    lo, hi = 1, max_facts
    while lo <= hi:                                   # token count is monotone in n_facts
        mid = (lo + hi) // 2
        p = prompt_text(q, kg, mid)
        n = count_tokens(p)
        if best is None or abs(n - target_tokens) < abs(best[2] - target_tokens):
            best = (p, mid, n)
        if n < target_tokens:
            lo = mid + 1
        else:
            hi = mid - 1
    return best[0], best[1]


def kg_overlap_scores(q: dict, kg: KGIndex) -> dict[int, float]:
    """B5 (no LLM): sum of IDF of entities a candidate shares with the user's LIKED games."""
    liked = set()
    for h in q["history"]:
        if h["liked"]:
            liked |= kg.facts.get(h["appid"], {}).keys()
    return {a: sum(kg.idf[e] for e in kg.facts.get(a, {}).keys() & liked) for a in q["candidates"]}
