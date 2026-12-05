"""LLM explanations for a ranker's top-10 (needs the `steamrec` env).

    python -m scripts.run_explain --set test --limit 500 --variants kg text names

--ranker hybrid (default, main method Ours-H since 2026-12-05): top-10 read from
  data/processed/runs/<set>_hybrid.jsonl; outputs data/processed/explain/<set>_<variant>.jsonl
--ranker kgscore: the KG scorer's top-10 (first run, 2026-12-05 00:20); outputs under
  data/processed/explain/kgscore/
KG paths always come from KGScorer.top_paths, which works for any recommended game.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import yaml

from src.rec import explain as E
from src.rec.kg_index import KGIndex
from src.rec.kg_scorer import KGScorer
from src.rec.llm import LLMRanker, parse_items

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"


def explain_dir(ranker: str) -> Path:
    return PROC / "explain" if ranker == "hybrid" else PROC / "explain" / ranker


def load_scorer() -> KGScorer:
    kg = KGIndex(PROC / "kg")
    co: dict[int, dict[int, float]] = {}
    with (PROC / "kg/co_liked.tsv").open(encoding="utf-8") as f:
        next(f)
        for line in f:
            a, b, w = line.split("\t")
            co.setdefault(int(a), {})[int(b)] = float(w)
            co.setdefault(int(b), {})[int(a)] = float(w)
    W = json.loads((PROC / "kg/scorer_weights.json").read_text())["weights"]
    return KGScorer(kg, co, W)


def main() -> None:
    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="test")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--variants", nargs="+", default=["kg", "text", "names"])
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--ranker", default="hybrid", choices=["hybrid", "kgscore"])
    args = ap.parse_args()
    scorer = load_scorer()
    qs = [json.loads(l) for l in (PROC / "questions" / f"{args.set}.jsonl").open(encoding="utf-8")][: args.limit]
    if args.ranker == "kgscore":
        recs = {q["qid"]: scorer.ranking(q)[:10] for q in qs}
    else:
        run = {r["qid"]: r["ranking"] for r in map(json.loads, (PROC / "runs" / f"{args.set}_hybrid.jsonl").open())}
        recs = {q["qid"]: run[q["qid"]][:10] for q in qs}
    ranker = LLMRanker(cfg["llm"]["model"], seed=cfg["seed"])
    out_dir = explain_dir(args.ranker)
    out_dir.mkdir(parents=True, exist_ok=True)
    for v in args.variants:
        path = out_dir / f"{args.set}_{v}.jsonl"
        if args.skip_existing and path.with_suffix(".summary.json").exists():
            continue
        prompts, info = [], []
        for q in qs:
            r = recs[q["qid"]]
            if v == "names":
                p, i = E.prompt_names(q, r, scorer.kg), {}
            else:
                kp = E.prompt_kg(q, r, scorer)
                if v == "kg":
                    p, i = kp, {}
                else:
                    t = ranker.count_tokens(kp)
                    p, n = E.prompt_text_matched(q, r, scorer, t, ranker.count_tokens)
                    i = {"n_facts": n, "kg_prompt_tokens": t, "text_prompt_tokens": ranker.count_tokens(p)}
            prompts.append(p)
            info.append(i)
        texts = [ranker.chat_text(E.SYSTEM, p) for p in prompts]
        from src.rec.llm import _sampling_params
        t0 = time.time()
        outs = ranker.llm.generate(texts, _sampling_params(1024, ranker.seed, 10))
        sec = time.time() - t0
        n_bad = 0
        with path.open("w", encoding="utf-8") as f:
            for q, o, i in zip(qs, outs, info):
                items = parse_items(o.outputs[0].text)
                n_bad += items is None
                reasons = {x["id"]: x.get("reason") for x in (items or []) if 1 <= x["id"] <= 10}
                f.write(json.dumps({"qid": q["qid"], "recs": recs[q["qid"]],
                                    "reasons": [reasons.get(k) for k in range(1, 11)],
                                    "prompt_tokens": len(o.prompt_token_ids),
                                    "output_tokens": len(o.outputs[0].token_ids), **i}) + "\n")
        summ = {"set": args.set, "ranker": args.ranker, "variant": v, "n": len(qs), "invalid_json_rate": n_bad / len(qs),
                "avg_prompt_tokens": float(np.mean([len(o.prompt_token_ids) for o in outs])),
                "avg_output_tokens": float(np.mean([len(o.outputs[0].token_ids) for o in outs])),
                "sec_per_user_batched": round(sec / len(qs), 3)}
        if v == "text":
            g = np.array([abs(i["text_prompt_tokens"] - i["kg_prompt_tokens"]) for i in info])
            summ.update({"avg_abs_token_gap_vs_kg": float(g.mean()), "within_500_tokens_rate": float(np.mean(g <= 500)),
                         "avg_n_facts": float(np.mean([i["n_facts"] for i in info]))})
        path.with_suffix(".summary.json").write_text(json.dumps(summ, indent=2))
        print(json.dumps(summ), flush=True)
    print("EXPLAIN_DONE", flush=True)


if __name__ == "__main__":
    main()
