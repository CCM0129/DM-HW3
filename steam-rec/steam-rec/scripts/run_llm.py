"""Run one LLM method on one question set (needs the `steamrec` conda env with vLLM).

Usage (from the repo root):
    python -m scripts.run_llm --set valid --method kg --k-paths 5
    python -m scripts.run_llm --set valid --method text --k-paths 5   # length-matched to kg K=5
    python -m scripts.run_llm --set valid --method names
Options: --limit N (first N questions, for smoke tests), --tag (suffix for the output name)

Outputs: data/processed/runs/<set>_<method>[_k<K>][_<tag>].jsonl  (one line per question)
         ... .summary.json  (metrics with bootstrap CI, invalid rate, tokens, seconds)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from src.eval.metrics import complete_ranking, rank_of, summarize
from src.rec.kg_index import KGIndex
from src.rec.llm import LLMRanker
from src.rec.prompts import SYSTEM, prompt_kg, prompt_names, prompt_text_matched

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="valid", choices=["valid", "test", "coldstart"])
    ap.add_argument("--method", required=True, choices=["names", "text", "kg"])
    ap.add_argument("--k-paths", type=int, default=5)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--model", default="Qwen/Qwen3-8B-FP8")
    args = ap.parse_args()

    kg = KGIndex(PROC / "kg")
    qs = [json.loads(l) for l in (PROC / "questions" / f"{args.set}.jsonl").open(encoding="utf-8")]
    qs = qs[: args.limit] if args.limit else qs
    ranker = LLMRanker(args.model)

    t0 = time.time()
    prompts, extra = [], []
    for q in qs:
        if args.method == "names":
            p, info = prompt_names(q, kg), {}
        elif args.method == "kg":
            p, info = prompt_kg(q, kg, args.k_paths), {}
        else:
            target = ranker.count_tokens(prompt_kg(q, kg, args.k_paths))
            p, n_facts = prompt_text_matched(q, kg, target, ranker.count_tokens)
            info = {"n_facts": n_facts, "kg_prompt_tokens": target,
                    "text_prompt_tokens": ranker.count_tokens(p)}
        prompts.append(p)
        extra.append(info)
    build_sec = time.time() - t0
    outs = ranker.rank(SYSTEM, prompts)

    name = f"{args.set}_{args.method}" + (f"_k{args.k_paths}" if args.method != "names" else "")
    name += f"_{args.tag}" if args.tag else ""
    out_dir = PROC / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    ranks, n_invalid, n_short = [], 0, 0
    with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
        for q, o, info in zip(qs, outs, extra):
            items = o["items"]
            ids = [it["id"] for it in items] if items else []
            top = [q["candidates"][i - 1] for i in ids if 1 <= i <= len(q["candidates"])]
            ranking = complete_ranking(top, q["candidates"])
            uniq_valid = len({a for a in top})
            n_invalid += items is None
            n_short += items is not None and uniq_valid < 10
            r = rank_of(q["target"], ranking)
            ranks.append(r)
            f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": r,
                                "ranking": ranking[:10],
                                "reasons": [it.get("reason") for it in items] if items else None,
                                "valid_json": items is not None, "unique_valid_ids": uniq_valid,
                                "prompt_tokens": o["prompt_tokens"],
                                "output_tokens": o["output_tokens"], **info,
                                "raw": o["raw"] if items is None else None}) + "\n")
    summary = {"set": args.set, "method": args.method,
               "k_paths": args.k_paths if args.method != "names" else None,
               "model": args.model, "metrics": summarize(ranks),
               "invalid_json_rate": round(n_invalid / len(qs), 4),
               "fewer_than_10_valid_ids_rate": round(n_short / len(qs), 4),
               "avg_prompt_tokens": round(float(np.mean([o["prompt_tokens"] for o in outs])), 1),
               "avg_output_tokens": round(float(np.mean([o["output_tokens"] for o in outs])), 1),
               "sec_per_user_batched": outs[0]["sec_per_user_batched"] if outs else None,
               "prompt_build_sec_total": round(build_sec, 1)}
    if args.method == "text":
        summary["avg_n_facts"] = round(float(np.mean([e["n_facts"] for e in extra])), 1)
        summary["avg_abs_token_gap_vs_kg"] = round(float(np.mean(
            [abs(e["text_prompt_tokens"] - e["kg_prompt_tokens"]) for e in extra])), 1)
        summary["max_abs_token_gap_vs_kg"] = int(max(
            abs(e["text_prompt_tokens"] - e["kg_prompt_tokens"]) for e in extra))
    (out_dir / f"{name}.summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
