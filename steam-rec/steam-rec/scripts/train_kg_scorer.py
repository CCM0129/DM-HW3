"""Plan P: build co_liked_with edges and fit relation weights (history period only).

Usage (from the repo root):  python -m scripts.train_kg_scorer
Outputs: data/processed/kg/co_liked.tsv          (full-history edges, used at valid/test time)
         data/processed/kg/scorer_weights.json   (feature weights + training/valid report)
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.linear_model import LogisticRegression

from src.eval.questions import build_questions, first_liked, sample_users
from src.rec.kg_index import KGIndex
from src.rec.kg_scorer import FEATURES, KGScorer, build_co_liked, features

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
CUT = "2025-01-01"           # pseudo split inside history: profile < CUT <= pseudo target
N_TRAIN_USERS = 20000


def ts(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())


def evaluate(qs, rank_fn) -> dict:
    hr, nd = [], []
    for q in qs:
        r = rank_fn(q).index(q["target"]) + 1
        hr.append(r <= 10)
        nd.append(1 / math.log2(r + 1) if r <= 10 else 0.0)
    return {"HR@10": round(float(np.mean(hr)), 4), "NDCG@10": round(float(np.mean(nd)), 4)}


def main() -> None:
    cfg = yaml.safe_load(open(ROOT / "configs/eval.yaml", encoding="utf-8"))
    sc = dict(cfg["kg_scorer"])
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-n", type=int, default=sc["top_n"])
    ap.add_argument("--min-co", type=int, default=sc["min_co"])
    ap.add_argument("--dry-run", action="store_true", help="report only, do not write files")
    args = ap.parse_args()
    sc.update(top_n=args.top_n, min_co=args.min_co)
    inter = pd.read_csv(PROC / "interactions.csv.gz", dtype={"author_steamid": str, "recommendationid": str},
                        usecols=["recommendationid", "author_steamid", "appid", "timestamp_created",
                                 "period", "label"])
    games = pd.read_csv(PROC / "games.csv")
    kg = KGIndex(PROC / "kg")
    hist = inter[inter["period"] == "history"].copy()

    # ---- pseudo-questions inside the history period
    cut = ts(CUT)
    pre = hist[hist["timestamp_created"] < cut]
    co_pre = build_co_liked(pre[pre["label"] == 1], sc["train_top_n"], sc["min_co"])
    h = hist.copy()
    h["period"] = np.where(h["timestamp_created"] < cut, "history", "pseudo")
    n_pre = pre.groupby("author_steamid").size()
    elig = set(n_pre[n_pre >= cfg["min_history_reviews"]].index)
    tg = first_liked(h[(h["period"] == "pseudo") & h["author_steamid"].isin(elig)])
    rng = np.random.default_rng([cfg["seed"], 99])
    tg = sample_users(tg, N_TRAIN_USERS, rng)
    train_q = build_questions(tg, h, games, cfg["n_negatives"], rng, "train")
    print(f"train questions: {len(train_q)} (eligible {len(tg)})", flush=True)

    X = np.vstack([features(q, kg, co_pre) for q in train_q])
    y = np.concatenate([[c == q["target"] for c in q["candidates"]] for q in train_q]).astype(int)
    lr = LogisticRegression(C=1.0, max_iter=2000, fit_intercept=True).fit(X, y)
    fitted = {f: float(w) for f, w in zip(FEATURES, lr.coef_[0])}
    print("fitted on history:", json.dumps({k: round(v, 3) for k, v in fitted.items()}))
    # final weights: content weights as fitted; co_liked weight tuned on valid (see eval.yaml)
    weights = {**fitted, "co_liked": float(sc["co_liked_weight"]), "disliked_co_liked": 0.0}

    # ---- full-history edges for valid/test, and a valid report
    co_full = build_co_liked(hist[hist["label"] == 1], sc["top_n"], sc["min_co"])
    if not args.dry_run:
      with (PROC / "kg/co_liked.tsv").open("w", encoding="utf-8") as f:
        f.write("head\ttail\tcosine\n")
        for a, nb in sorted(co_full.items()):
            for b, w in sorted(nb.items()):
                if a < b:
                    f.write(f"{a}\t{b}\t{w:.5f}\n")
    valid = [json.loads(l) for l in (PROC / "questions/valid.jsonl").open(encoding="utf-8")]
    full = KGScorer(kg, co_full, weights)
    full_nocold = KGScorer(kg, co_full, weights, cold_placement=False)
    cs_valid = [json.loads(l) for l in (PROC / "questions/coldstart_valid.jsonl").open(encoding="utf-8")]
    content_only = KGScorer(kg, co_full, {k: (v if k not in ("co_liked", "disliked_co_liked") else 0.0)
                                          for k, v in weights.items()})
    co_only = KGScorer(kg, co_full, {"co_liked": 1.0})
    report = {"train_questions": len(train_q),
              "train_in_sample_fitted": evaluate(train_q, KGScorer(kg, co_pre, fitted).ranking),
              "valid": {"kg_scorer_full": evaluate(valid, full.ranking),
                        "kg_scorer_full_no_cold_placement": evaluate(valid, full_nocold.ranking),
                        "kg_scorer_content_only": evaluate(valid, content_only.ranking),
                        "co_liked_only": evaluate(valid, co_only.ranking)},
              "coldstart_valid": {"kg_scorer_full": evaluate(cs_valid, full.ranking),
                                  "kg_scorer_full_no_cold_placement": evaluate(cs_valid, full_nocold.ranking),
                                  "kg_scorer_content_only": evaluate(cs_valid, content_only.ranking)},
              "n_co_liked_edges": sum(len(v) for v in co_full.values()) // 2,
              "games_with_co_liked": len(co_full)}
    print(json.dumps(report, indent=1))
    if not args.dry_run:
      (PROC / "kg/scorer_weights.json").write_text(json.dumps(
        {"features": FEATURES, "weights": weights, "fitted_on_history": fitted, "intercept": float(lr.intercept_[0]),
         "config": {**sc, "cut": CUT, "n_train_users": N_TRAIN_USERS}, "report": report}, indent=2))


if __name__ == "__main__":
    main()
