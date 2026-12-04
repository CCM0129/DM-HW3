"""Entity-level grounding of LLM reasons: KG entity labels mentioned in a reason are
'supported' if the entity is linked to the recommended candidate in the KG."""
import json, re, sys
from collections import defaultdict
import numpy as np
sys.path.insert(0, ".")
from pathlib import Path
from src.rec.kg_index import KGIndex
P = Path("data/processed"); kg = KGIndex(P/"kg")
# label -> set of entity ids (labels can be shared); skip very short / generic labels
lab2ent = defaultdict(set)
for g, fs in kg.facts.items():
    for e, (r, lab) in fs.items():
        if len(lab) >= 4: lab2ent[lab.lower()].add(e)
labels = sorted(lab2ent, key=len, reverse=True)
pat = re.compile(r"(?<![\w])(" + "|".join(re.escape(l) for l in labels) + r")(?![\w])", re.I)
names = {n.lower() for n in kg.names.values()}
def check(reason, cand, hist):
    found = {m.group(1).lower() for m in pat.finditer(reason or "")} - names
    if not found: return 0, 0, 0
    cf = set(kg.facts.get(cand, {})); hf = set().union(*[set(kg.facts.get(h, {})) for h in hist]) if hist else set()
    sup = sum(bool(lab2ent[l] & cf) for l in found)
    # claim is a "shared" one if the label is linked to the candidate AND a history game
    shared = sum(bool(lab2ent[l] & cf & hf) for l in found)
    return len(found), sup, shared
qs = {json.loads(l)["qid"]: json.loads(l) for l in open(P/"questions/valid.jsonl")}
for n in ["names", "text_k3", "kg_k3", "kga_k3", "texta_k3"]:
    m = s = sh = nr = with_ent = 0
    for l in open(P/f"runs/valid_rr20x3_{n}.jsonl"):
        r = json.loads(l); hist = [h["appid"] for h in qs[r["qid"]]["history"]]
        o = r["orders"][0]
        if not o["reasons"]: continue
        for a, rs in zip(o["top"], o["reasons"]):
            k, su, shd = check(rs, a, hist); nr += 1; with_ent += k > 0; m += k; s += su; sh += shd
    print(f"{n:9s} reasons {nr}  mention>=1 KG entity {100*with_ent/nr:.0f}%  entity mentions {m}  supported by candidate {100*s/max(m,1):.1f}%  shared w/ history {100*sh/max(m,1):.1f}%")
