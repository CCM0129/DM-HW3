"""KG lookup shared by the KG prompt (Ours), the metadata-text prompt (B4) and KG-overlap (B5).

Entity informativeness = IDF over games: idf(e) = log(N / #games linked to e).
A rare entity (same series, same composer) says more than a common one
(single-player, Action), so both path selection (Ours) and attribute selection (B4)
rank by IDF — the same criterion, so neither method gets a better selection rule.
"""
from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path

REL_NAME = {"developed_by": "developer", "published_by": "publisher", "has_genre": "genre",
            "has_mode": "mode", "has_tag": "tag", "in_series": "series",
            "in_franchise": "franchise", "has_fine_genre": "fine genre",
            "composed_by": "composer", "created_by": "creator"}


class KGIndex:
    def __init__(self, kg_dir: Path):
        self.names: dict[int, str] = {}
        with (kg_dir / "games.tsv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                self.names[int(row["appid"])] = row["name"]
        # game -> {entity_id: (relation, label)}; one entity can appear under several
        # relations for one game (developer AND publisher) -> keep the first by REL_NAME order
        order = {r: i for i, r in enumerate(REL_NAME)}
        self.facts: dict[int, dict[str, tuple[str, str]]] = defaultdict(dict)
        with (kg_dir / "triples.tsv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                g = int(row["head"].split(":", 1)[1])
                e, rel = row["tail"], row["relation"]
                cur = self.facts[g].get(e)
                if cur is None or order[rel] < order[cur[0]]:
                    self.facts[g][e] = (rel, row["tail_label"])
        n = len(self.names)
        deg = defaultdict(int)
        for fs in self.facts.values():
            for e in fs:
                deg[e] += 1
        self.idf = {e: math.log(n / d) for e, d in deg.items()}

    def name(self, appid: int) -> str:
        return self.names.get(appid, str(appid))

    def ranked_facts(self, appid: int) -> list[tuple[str, str, str]]:
        """(entity, relation, label) of one game, most informative first."""
        fs = self.facts.get(appid, {})
        return sorted(((e, r, lab) for e, (r, lab) in fs.items()),
                      key=lambda x: (-self.idf[x[0]], x[2]))

    def shared_paths(self, cand: int, history: list[dict]) -> list[dict]:
        """2-hop paths history game -> shared entity <- candidate, grouped by entity,
        most informative entity first. history items: {"appid", "liked"}."""
        cf = self.facts.get(cand, {})
        groups: dict[str, dict] = {}
        for h in history:
            for e in cf.keys() & self.facts.get(h["appid"], {}).keys():
                g = groups.setdefault(e, {"entity": e, "relation": cf[e][0], "label": cf[e][1],
                                          "idf": self.idf[e], "liked": [], "disliked": []})
                g["liked" if h["liked"] else "disliked"].append(self.name(h["appid"]))
        return sorted(groups.values(), key=lambda g: (-g["idf"], g["label"]))
