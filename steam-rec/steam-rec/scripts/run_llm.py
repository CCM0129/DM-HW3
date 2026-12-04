"""Run LLM methods on one question set (needs the `steamrec` conda env with vLLM).

Two-stage by default (configs/eval.yaml `llm`): B5 shortlists 20 candidates, the LLM
reranks them in 3 random orders, Borda count; see src/rec/rerank.py.

Usage (from the repo root; the model is loaded once for all runs):
    python -m scripts.run_llm --set valid --runs names kg:3 kg:5 text:3 text:5
      names    B3, candidate names only
      kg:K     Ours, top-K KG paths per candidate
      text:K   B4, metadata text length-matched to the kg:K prompt of the same question
      kga:K    Ours (final variant): kg:K + each candidate's own top-K attributes
      texta:K  B4 length-matched to the kga:K prompt
Options: --limit N (first N questions, smoke tests), --tag (suffix for output names),
         --skip-existing (resume: skip runs that already have a summary),
         --shortlist 0 --orders 1 --names-per-path 0  -> the original single-stage setup

Outputs: data/processed/runs/<set>_<prefix><method>[_k<K>][_<tag>].jsonl  (one line per question)
         ... .summary.json  (metrics with bootstrap CI, invalid rate, tokens, seconds)
         prefix = "rr<shortlist>x<orders>_" for two-stage runs, "" for single-stage.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import yaml

from src.eval.metrics import rank_of, summarize
from src.rec.kg_index import KGIndex
from src.rec.llm import LLMRanker
from src.rec.prompts import SYSTEM, prompt_kg, prompt_names, prompt_text_matched
from src.rec.rerank import borda, first_stage, shown_orders

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"


def run_name(spec: str, args) -> str:
    method, _, k = spec.partition(":")
    prefix = f"rr{args.shortlist}x{args.orders}_" if args.shortlist else ""
    return f"{args.set}_{prefix}{method}" + (f"_k{k}" if k else "") + (f"_{args.tag}" if args.tag else "")


def build_prompt(method: str, k: int | None, q: dict, kg: KGIndex, ranker: LLMRanker,
                 names_per_path: int | None) -> tuple[str, dict]:
    if method == "names":
        return prompt_names(q, kg), {}
    n_attr = k if method in {"kga", "texta"} else 0      # texta = B4 matched to kga
    kg_prompt = prompt_kg(q, kg, k, names_per_path, n_attr)
    if method in {"kg", "kga"}:
        return kg_prompt, {}
    target = ranker.count_tokens(kg_prompt)
    p, n_facts = prompt_text_matched(q, kg, target, ranker.count_tokens)
    return p, {"n_facts": n_facts, "kg_prompt_tokens": target,
               "text_prompt_tokens": ranker.count_tokens(p)}


def run_one(spec: str, qs: list[dict], kg: KGIndex, ranker: LLMRanker, args, seed: int) -> dict:
    method, _, k = spec.partition(":")
    k = int(k) if k else None
    assert method in {"names", "kg", "text", "kga", "texta"} and (method == "names") == (k is None), spec
    npp = args.names_per_path or None

    # build every (question, order) prompt
    plan, prompts, infos = [], [], []
    for q in qs:
        base, sl = first_stage(q, kg, args.shortlist)
        orders = shown_orders(q["qid"], sl, args.orders, seed, shuffle=bool(args.shortlist))
        plan.append((q, base, sl, orders))
        for perm in orders:
            p, info = build_prompt(method, k, {**q, "candidates": perm}, kg, ranker, npp)
            prompts.append(p)
            infos.append(info)
    n_cands = len(plan[0][2])
    outs, sec = ranker.rank(SYSTEM, prompts, n_cands)

    name = run_name(spec, args)
    out_dir = PROC / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    ranks, in_sl, calls = [], [], []
    it = iter(zip(outs, infos))
    with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
        for q, base, sl, orders in plan:
            per_order, tops = [], []
            for perm in orders:
                o, info = next(it)
                items = o["items"]
                ids = [x["id"] for x in items] if items else []
                top = list(dict.fromkeys(perm[i - 1] for i in ids if 1 <= i <= len(perm)))
                tops.append(top)
                call = {"valid_json": items is not None, "unique_valid_ids": len(top),
                        "prompt_tokens": o["prompt_tokens"], "output_tokens": o["output_tokens"], **info}
                calls.append(call)
                per_order.append({"order": perm, "top": top,
                                  "reasons": [x.get("reason") for x in items] if items else None,
                                  **call, "raw": o["raw"] if items is None else None})
            ranking = borda(tops, sl) + base[len(sl):]
            r = rank_of(q["target"], ranking)
            ranks.append(r)
            in_sl.append(q["target"] in sl)
            f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": r,
                                "ranking": ranking[:10], "target_in_shortlist": q["target"] in sl,
                                "orders": per_order}) + "\n")

    summary = {"set": args.set, "method": method, "k_paths": k, "model": args.model,
               "shortlist": args.shortlist, "n_orders": len(plan[0][3]),
               "names_per_path": npp, "metrics": summarize(ranks),
               "shortlist_recall": round(float(np.mean(in_sl)), 4),
               "invalid_json_rate_per_call": round(float(np.mean([not c["valid_json"] for c in calls])), 4),
               "fewer_than_10_valid_ids_rate_per_call": round(float(np.mean(
                   [c["valid_json"] and c["unique_valid_ids"] < 10 for c in calls])), 4),
               "avg_prompt_tokens_per_call": round(float(np.mean([c["prompt_tokens"] for c in calls])), 1),
               "avg_output_tokens_per_call": round(float(np.mean([c["output_tokens"] for c in calls])), 1),
               "llm_calls_per_user": len(calls) / len(qs),
               "sec_per_user_batched": round(sec / len(qs), 3)}
    if method in {"text", "texta"}:
        gaps = np.array([abs(c["text_prompt_tokens"] - c["kg_prompt_tokens"]) for c in calls])
        summary.update({"avg_n_facts": round(float(np.mean([c["n_facts"] for c in calls])), 1),
                        "avg_abs_token_gap_vs_kg": round(float(gaps.mean()), 1),
                        "max_abs_token_gap_vs_kg": int(gaps.max()),
                        "within_500_tokens_rate": round(float(np.mean(gaps <= 500)), 4)})
    (out_dir / f"{name}.summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    m = summary["metrics"]
    print(f"[{name}] HR@10 {m['HR@10']['mean']} {m['HR@10']['ci95']}  NDCG@10 {m['NDCG@10']['mean']}"
          f"  invalid {summary['invalid_json_rate_per_call']}  {summary['sec_per_user_batched']} s/user",
          flush=True)
    return summary


def main() -> None:
    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    llm = cfg["llm"]
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="valid", choices=["valid", "test", "coldstart"])
    ap.add_argument("--runs", nargs="+", required=True, help="names | kg:K | text:K")
    ap.add_argument("--shortlist", type=int, default=llm["shortlist"])
    ap.add_argument("--orders", type=int, default=llm["n_orders"])
    ap.add_argument("--names-per-path", type=int, default=llm["names_per_path"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--model", default=llm["model"])
    ap.add_argument("--skip-existing", action="store_true",
                    help="skip runs whose .summary.json already exists (resume after a crash)")
    args = ap.parse_args()
    if not args.shortlist:
        args.orders = 1

    kg = KGIndex(PROC / "kg")
    qs = [json.loads(l) for l in (PROC / "questions" / f"{args.set}.jsonl").open(encoding="utf-8")]
    qs = qs[: args.limit] if args.limit else qs
    ranker = LLMRanker(args.model, seed=cfg["seed"])
    for spec in args.runs:
        if args.skip_existing and (PROC / "runs" / f"{run_name(spec, args)}.summary.json").exists():
            print(f"skip {run_name(spec, args)} (exists)", flush=True)
            continue
        run_one(spec, qs, kg, ranker, args, cfg["seed"])
    print("ALL_RUNS_DONE", flush=True)


if __name__ == "__main__":
    main()
