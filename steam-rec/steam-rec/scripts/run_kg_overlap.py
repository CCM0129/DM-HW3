"""B5 KG-overlap (no LLM): rank candidates by the summed IDF of KG entities they share
with the user's liked history games. Ties keep the fixed candidate order.

Usage: python -m scripts.run_kg_overlap --set valid
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.eval.metrics import rank_of, summarize
from src.rec.kg_index import KGIndex
from src.rec.prompts import kg_overlap_scores

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="valid", choices=["valid", "test", "coldstart", "coldstart_valid"])
    args = ap.parse_args()
    kg = KGIndex(PROC / "kg")
    qs = [json.loads(l) for l in (PROC / "questions" / f"{args.set}.jsonl").open(encoding="utf-8")]
    out_dir = PROC / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    ranks = []
    with (out_dir / f"{args.set}_kg_overlap.jsonl").open("w", encoding="utf-8") as f:
        for q in qs:
            s = kg_overlap_scores(q, kg)
            ranking = sorted(q["candidates"], key=lambda a: -s[a])   # stable sort
            r = rank_of(q["target"], ranking)
            ranks.append(r)
            f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": r,
                                "ranking": ranking[:10]}) + "\n")
    summary = {"set": args.set, "method": "kg_overlap", "metrics": summarize(ranks)}
    (out_dir / f"{args.set}_kg_overlap.summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
