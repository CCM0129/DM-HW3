"""Stage 4: build the game knowledge graph (content only; decided 2026-12-04).

Relations
---------
Steam store (appdetails):
  developed_by, published_by   company names, normalized (legal suffixes dropped);
                               port-only credits such as "Feral Interactive (Mac)" are dropped
  has_genre                    Steam genres (21 values)
  has_mode                     gameplay-relevant categories only (single-player, co-op, PvP,
                               MMO, VR, controller, mods, in-app purchases); technical ones
                               (achievements, cloud, trading cards, ...) are dropped
SteamSpy:
  has_tag                      top-K community tags by votes, excluding tags that repeat one
                               of the game's Steam genres. Current snapshot -> Limitations.
Wikidata (joined on Steam app id):
  in_series                    P179
  in_franchise                 P8345 media franchise + P1434 fictional universe; dropped when
                               it repeats the game's series (e.g. Hollow Knight)
  has_fine_genre               P136
  composed_by                  P86
  created_by                   P57 director + P287 designer

Companies and people share one node namespace ("agent:"), so a solo developer credited
as developer on one game and as designer on another (Edmund McMillen: Mewgenics /
The Binding of Isaac) becomes one node.

No interaction-derived edges (no co-liked, popularity or rating): the KG must work for
cold-start games and must not mix collaborative signals into the content comparison.
B4 (LLM + metadata text) receives exactly these triples, flattened into text.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

MODE_MAP = {
    "Single-player": "single-player",
    "Multi-player": "multiplayer",
    "Co-op": "co-op", "Online Co-op": "online co-op", "LAN Co-op": "co-op",
    "Shared/Split Screen Co-op": "local co-op",
    "PvP": "PvP", "Online PvP": "online PvP", "LAN PvP": "PvP",
    "Shared/Split Screen PvP": "local PvP", "Shared/Split Screen": "local multiplayer",
    "MMO": "MMO",
    "VR Supported": "VR", "VR Support": "VR", "VR Only": "VR only",
    "Full controller support": "full controller support",
    "Steam Workshop": "mod support (Steam Workshop)",
    "In-App Purchases": "in-app purchases",
}
_PORT = re.compile(r"\((mac|linux|macos|mac/linux|linux/mac|os x)\)\s*$", re.I)
_SUFFIX = re.compile(r"[,\s]+(inc\.?|llc|ltd\.?|co\.?,?\s*ltd\.?|corporation|corp\.?|gmbh|s\.a\.|sa|ab|"
                     r"s\.r\.o\.|limited|k\.k\.|pty\.? ltd\.?|b\.v\.)$", re.I)


def norm_company(name: str) -> str | None:
    """Display name with legal suffixes removed; None for port-only credits."""
    name = (name or "").strip()
    if not name or _PORT.search(name):
        return None
    prev = None
    while prev != name:
        prev, name = name, _SUFFIX.sub("", name).strip(" ,")
    return name or None


def _key(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.casefold()).strip()   # unicode-aware: keeps CJK names


def _compact(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.casefold())


# SteamSpy tag (compact) -> has_mode value (compact) it duplicates
TAG_ALIAS = {"massivelymultiplayer": "mmo", "splitscreen": "localmultiplayer",
             "localcoop": "localcoop", "controller": "fullcontrollersupport"}


def _franchise_key(s: str) -> str:
    return re.sub(r"\buniverse\b", "", _key(s)).strip()


def build_triples(games: list[dict], details: dict[int, dict], tags: dict[int, dict],
                  wikidata: list[dict], top_k_tags: int = 10) -> list[tuple[str, str, str, str]]:
    """Return (head, relation, tail_id, tail_label) with head = 'game:<appid>'."""
    wd = defaultdict(lambda: defaultdict(list))
    for r in wikidata:
        if r["label"] != r["qid"]:                       # drop facts without an English label
            wd[r["appid"]][r["pid"]].append(r["label"])

    triples: set[tuple[str, str, str, str]] = set()

    def add(appid, rel, etype, label):
        if label:
            triples.add((f"game:{appid}", rel, f"{etype}:{_key(label)}", label))

    for g in games:
        a = g["appid"]
        d = details.get(a) or {}
        for name in d.get("developers") or []:
            add(a, "developed_by", "agent", norm_company(name))
        for name in d.get("publishers") or []:
            add(a, "published_by", "agent", norm_company(name))
        genres = [x["description"] for x in d.get("genres") or []]
        for x in genres:
            add(a, "has_genre", "genre", x)
        modes = {MODE_MAP[c["description"]] for c in d.get("categories") or []
                 if c["description"] in MODE_MAP}
        for m in modes:
            add(a, "has_mode", "mode", m)
        # skip tags that only repeat this game's genres or modes ("Singleplayer" vs the
        # single-player mode) so the top-K slots go to informative tags
        dup = {_compact(x) for x in genres} | {_compact(m) for m in modes}
        ranked = sorted((tags.get(a) or {}).items(), key=lambda kv: -kv[1])
        kept = [t for t, _ in ranked
                if TAG_ALIAS.get(_compact(t), _compact(t)) not in dup][:top_k_tags]
        for t in kept:
            add(a, "has_tag", "tag", t)
        w = wd.get(a, {})
        series = w.get("P179", [])
        for s in series:
            add(a, "in_series", "series", s)
        series_keys = {_franchise_key(s) for s in series}
        for f in w.get("P8345", []) + w.get("P1434", []):
            if _franchise_key(f) not in series_keys:
                add(a, "in_franchise", "franchise", f)
        for x in w.get("P136", []):
            add(a, "has_fine_genre", "fine_genre", x)
        for x in w.get("P86", []):
            add(a, "composed_by", "agent", x)
        for x in w.get("P57", []) + w.get("P287", []):
            add(a, "created_by", "agent", x)
    # in_franchise can still repeat across P8345/P1434 with different labels -> same key dedup
    seen, out = set(), []
    for h, r, t, lab in sorted(triples):
        if (h, r, t) not in seen:
            seen.add((h, r, t))
            out.append((h, r, t, lab))
    return out


def kg_stats(triples: list[tuple[str, str, str, str]], n_games: int) -> dict:
    by_rel = defaultdict(list)
    for h, r, t, _ in triples:
        by_rel[r].append((h, t))
    stats = {"n_triples": len(triples), "n_entities": len({t for _, _, t, _ in triples}),
             "relations": {}}
    for r, pairs in sorted(by_rel.items()):
        deg = Counter(t for _, t in pairs)
        stats["relations"][r] = {
            "triples": len(pairs), "games_covered": len({h for h, _ in pairs}),
            "coverage": round(len({h for h, _ in pairs}) / n_games, 3),
            "entities": len(deg), "entities_shared_by_2plus_games": sum(1 for v in deg.values() if v >= 2),
            "top": deg.most_common(5)}
    per_game = Counter(h for h, _, _, _ in triples)
    stats["triples_per_game"] = {"mean": round(sum(per_game.values()) / n_games, 1),
                                 "min": min(per_game.values()), "max": max(per_game.values())}
    return stats
