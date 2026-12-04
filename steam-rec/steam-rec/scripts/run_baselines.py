"""Stage 6: non-LLM rankers on every question set, same output format as run_llm.

    python -m scripts.run_baselines              # tune BPR on valid, then write all runs

Runs written to data/processed/runs/<set>_<name>.jsonl + .summary.json:
  mostpop            B1, true history positive counts
  bpr                B2, BPR-MF (hyperparameters chosen on valid NDCG@10)
  kgscore            Ours: KG scorer (content + co_liked_with), configs/eval.yaml kg_scorer
  kgscore_content    ablation: content relations only (co_liked weight 0)
  kgscore_coliked    ablation: co_liked_with only
  kgscore_nocold     Ours before the cold-placement fix (disclosed: flaw seen on the cold-start test set)
  itemknn            B2b, item-item cosine CF on history positives (no threshold)
(B5 KG-overlap: scripts/run_kg_overlap.py.)  Needs torch (run in the `steamrec` env).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.eval.metrics import rank_of, summarize
from src.rec.baselines import BPRMF, mostpop_ranking, true_positive_counts
from src.rec.kg_index import KGIndex
from src.rec.kg_scorer import KGScorer, build_co_liked

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
SETS = ["valid", "coldstart_valid", "test", "coldstart"]
# round 1 (dim {32,64,128} x reg {1e-4,1e-3}, 12 epochs) peaked at the edge (reg 1e-3, last
# epoch); round 2 (dim {64,128} x reg {1e-3,3e-3,1e-2}, 30 epochs) peaked at dim 128, reg 1e-2,
# epoch 29 (edge again) -> round 3 grid below; all logs kept in runs/bpr_tuning_round*.json
BPR_GRID = [{"dim": d, "reg": r, "lr": 0.01} for d in (128, 256) for r in (1e-2, 3e-2)]
BPR_EPOCHS = 60


def load_qs(name: str) -> list[dict]:
    return [json.loads(l) for l in (PROC / "questions" / f"{name}.jsonl").open(encoding="utf-8")]


def ndcg(qs, rank_fn) -> float:
    v = []
    for q in qs:
        r = rank_fn(q).index(q["target"]) + 1
        v.append(1 / math.log2(r + 1) if r <= 10 else 0.0)
    return float(np.mean(v))


def write_run(set_name: str, name: str, qs: list[dict], rank_fn, extra: dict | None = None) -> dict:
    out_dir = PROC / "runs"
    ranks = []
    t0 = time.time()
    with (out_dir / f"{set_name}_{name}.jsonl").open("w", encoding="utf-8") as f:
        for q in qs:
            rk = rank_fn(q)
            r = rank_of(q["target"], rk)
            ranks.append(r)
            f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": r, "ranking": rk[:10]}) + "\n")
    s = {"set": set_name, "method": name, "metrics": summarize(ranks),
         "sec_per_user": round((time.time() - t0) / len(qs), 5), **(extra or {})}
    (out_dir / f"{set_name}_{name}.summary.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
    m = s["metrics"]
    print(f"[{set_name}_{name}] HR@10 {m['HR@10']['mean']} {m['HR@10']['ci95']}  NDCG@10 {m['NDCG@10']['mean']}",
          flush=True)
    return s


def main() -> None:
    cfg = yaml.safe_load(open(ROOT / "configs/eval.yaml", encoding="utf-8"))
    pop = true_positive_counts(ROOT / "data/raw/review_counts.jsonl")
    inter = pd.read_csv(PROC / "interactions.csv.gz", dtype={"author_steamid": str},
                        usecols=["author_steamid", "appid", "period", "label"])
    pos = inter[(inter["period"] == "history") & (inter["label"] == 1)]
    qs = {s: load_qs(s) for s in SETS}

    # ---- B2: BPR-MF grid on valid (per-epoch NDCG@10), retrain best config
    import torch
    torch.set_num_threads(8)
    best = None
    log = []
    for hp in BPR_GRID:
        m = BPRMF(pos, dim=hp["dim"], seed=cfg["seed"])
        opt = m.optimizer(hp["lr"])
        for ep in range(1, BPR_EPOCHS + 1):
            loss = m.fit_epoch(opt, hp["reg"])
            nd = ndcg(qs["valid"], lambda q: m.ranking(q, pop))
            log.append({**hp, "epoch": ep, "loss": round(loss, 4), "valid_ndcg10": round(nd, 4)})
            print(log[-1], flush=True)
            if best is None or nd > best[1]:
                best = ({**hp, "epochs": ep}, nd)
    hp = best[0]
    print("BPR best:", best, flush=True)
    m = BPRMF(pos, dim=hp["dim"], seed=cfg["seed"])
    opt = m.optimizer(hp["lr"])
    for _ in range(hp["epochs"]):
        m.fit_epoch(opt, hp["reg"])
    (PROC / "runs/bpr_tuning_round3.json").write_text(json.dumps({"best": hp, "log": log}, indent=1))

    # ---- KG scorer (Ours) and ablations
    kg = KGIndex(PROC / "kg")
    co: dict[int, dict[int, float]] = {}
    with (PROC / "kg/co_liked.tsv").open(encoding="utf-8") as f:
        next(f)
        for line in f:
            a, b, w = line.split("\t")
            co.setdefault(int(a), {})[int(b)] = float(w)
            co.setdefault(int(b), {})[int(a)] = float(w)
    W = json.loads((PROC / "kg/scorer_weights.json").read_text())["weights"]
    ours = KGScorer(kg, co, W)
    content = KGScorer(kg, co, {**W, "co_liked": 0.0, "disliked_co_liked": 0.0})
    coliked = KGScorer(kg, co, {"co_liked": 1.0})
    nocold = KGScorer(kg, co, W, cold_placement=False)
    knn = KGScorer(kg, build_co_liked(pos, top_n=10**6, min_co=1), {"co_liked": 1.0}, cold_placement=False)

    for s in SETS:
        write_run(s, "mostpop", qs[s], lambda q: mostpop_ranking(q, pop))
        write_run(s, "bpr", qs[s], lambda q: m.ranking(q, pop), {"hparams": hp})
        write_run(s, "kgscore", qs[s], ours.ranking)
        write_run(s, "kgscore_content", qs[s], content.ranking)
        write_run(s, "kgscore_coliked", qs[s], coliked.ranking)
        write_run(s, "kgscore_nocold", qs[s], nocold.ranking)
        write_run(s, "itemknn", qs[s], knn.ranking)


if __name__ == "__main__":
    main()
