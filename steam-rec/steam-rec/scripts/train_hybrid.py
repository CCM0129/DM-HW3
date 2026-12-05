"""Supplementary experiment A: LTR hybrid of KG + CF signals (src/rec/hybrid.py). Also B2c EASE.

    python -m scripts.train_hybrid             # build models + features, train, select on valid
    python -m scripts.train_hybrid --write-runs  # write runs for every set with the selected config

Resumable: every model / feature matrix is cached under data/processed/hybrid/.
Selection (valid only): feature variant x num_leaves by valid NDCG@10; cold-start handling
(raw LTR score vs the KG scorer's parameter-free cold placement) by coldstart_valid NDCG@10.

REVISION (2026-12-05, disclosed): the valid-NDCG selection above picked full_ctx (+ popularity
and release-age features) with raw cold-start scores. Two valid-side robustness checks showed
that both choices exploit artefacts of the question sets rather than user preference:
  - popularity-weighted valid HR@10: full_ctx 0.442 vs full 0.565 (the capped crawl makes
    targets uniform over games, so the popularity feature learns "less popular = target");
  - full-catalogue coldstart_valid HR@20: raw 0.044 vs KG scorer 0.096 (in the sampled set the
    target is the only new game, so "new = target" works there and nowhere else; the same
    reason the gamma bonus was rejected for the KG scorer).
FINAL is therefore `full` (KG + CF features, no popularity / release age) with the KG scorer's
cold placement. The test set had been scored with the pre-revision choice before this
decision; that run is kept as the ablation `hybrid_ctx`.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.stats import rankdata

from src.eval.questions import build_questions, first_liked, sample_users
from src.rec.baselines import BPRMF, EASE, true_positive_counts
from src.rec.hybrid import ALL_FEATS, VARIANTS, FeatureBuilder, cosine_matrix
from src.rec.kg_index import KGIndex
from src.rec.kg_scorer import CONTENT_RELS, features as kg_features

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
OUT = PROC / "hybrid"
CUT = "2025-01-01"
N_TRAIN_USERS = 50000
EASE_LAMBDA = 3000           # chosen on valid NDCG@10 over {10..100000} (flat; see CLAUDE.md)
SETS = ["valid", "coldstart_valid", "test", "coldstart"]
LEAVES = [31, 127]
FINAL = {"variant": "full", "cold_handling": "cold_placed"}       # see REVISION in the docstring
RUN_SPECS = [  # (run name, feature variant, cold-start handling); num_leaves from the valid selection
    ("hybrid", FINAL["variant"], FINAL["cold_handling"]),
    ("hybrid_cf_only", "cf_only", FINAL["cold_handling"]),        # ablation: no KG content features
    ("hybrid_ctx", "full_ctx", "raw"),                            # pre-revision valid selection
]


def ts(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def build_models(tag: str, pos: pd.DataFrame, ix: dict[int, int], windows: list[str], cfg: dict) -> dict:
    f = OUT / f"models_{tag}.npz"
    if f.exists():
        z = np.load(f, allow_pickle=True)
        return {k: z[k] for k in z.files}
    log(f"[{tag}] co_liked / itemknn / EASE")
    n = len(ix)
    co5 = cosine_matrix(pos, ix, cfg["kg_scorer"]["min_co"])
    knn = cosine_matrix(pos, ix, 1)
    e = EASE(pos, EASE_LAMBDA)
    B = np.zeros((n, n))
    sub = np.array([ix[int(a)] for a in e.item_ids])
    B[np.ix_(sub, sub)] = e.B
    warm = np.zeros(n, bool)
    warm[sub] = True
    cnt = np.zeros(n)
    for r in map(json.loads, (ROOT / "data/raw/review_counts.jsonl").open()):
        if r["window"] in windows and r["appid"] in ix:
            cnt[ix[r["appid"]]] += r["positive"] or 0
    log_pop = np.log1p(cnt / len(windows))
    log(f"[{tag}] BPR-MF")
    import torch
    torch.set_num_threads(8)
    hp = json.loads((PROC / "runs/bpr_tuning_round3.json").read_text())["best"]
    m = BPRMF(pos, dim=hp["dim"], seed=cfg["seed"])
    opt = m.optimizer(hp["lr"])
    for ep in range(hp["epochs"]):
        m.fit_epoch(opt, hp["reg"])
    V = np.zeros((n, hp["dim"]), np.float32)
    b = np.zeros(n, np.float32)
    rows = np.array([ix[int(a)] for a in m.items])
    cols = np.array(list(m.items.values()))
    V[rows] = m.V.weight.detach().numpy()[cols]
    b[rows] = m.b.weight.detach().numpy()[cols, 0]
    users = np.array(list(m.users.keys()))
    U = m.U.weight.detach().numpy()[np.array(list(m.users.values()))]
    d = dict(co5=co5, knn=knn, ease_B=B, warm=warm, log_pop=log_pop, bpr_U=U, bpr_V=V, bpr_b=b, bpr_users=users)
    np.savez(f, **d)
    log(f"[{tag}] saved")
    return d


def builder(d: dict, kg, ix, playtime, release_ts) -> FeatureBuilder:
    bpr = {"users": {u: i for i, u in enumerate(d["bpr_users"])}, "U": d["bpr_U"], "V": d["bpr_V"], "b": d["bpr_b"]}
    return FeatureBuilder(kg, ix, d["co5"], d["knn"], d["ease_B"], bpr, d["warm"], playtime, d["log_pop"], release_ts)


def feats(name: str, qs: list[dict], fb: FeatureBuilder) -> np.ndarray:
    f = OUT / f"X_{name}.npy"
    if f.exists():
        return np.load(f)
    log(f"features {name} ({len(qs)} questions)")
    X = np.vstack([fb.matrix(q, q["target_ts"]) for q in qs]).astype(np.float32)
    np.save(f, X)
    return X


def ndcg_hr(ranks: np.ndarray) -> dict:
    return {"HR@10": round(float((ranks <= 10).mean()), 4),
            "NDCG@10": round(float(np.where(ranks <= 10, 1 / np.log2(ranks + 1), 0).mean()), 4)}


def scores_to_ranks(qs, s: np.ndarray) -> np.ndarray:
    s = s.reshape(len(qs), -1)
    ranks = []
    for q, row in zip(qs, s):
        order = np.argsort(-row, kind="stable")
        ranks.append(int(np.where(np.array(q["candidates"])[order] == q["target"])[0][0]) + 1)
    return np.array(ranks)


def cold_place(qs, s: np.ndarray, X: np.ndarray, wc: np.ndarray) -> np.ndarray:
    """KG scorer's cold placement: a cold candidate at content-score percentile p within the
    question gets the p-quantile of the warm candidates' scores. Warm order unchanged."""
    s = s.reshape(len(qs), -1).copy()
    Xr = X.reshape(len(qs), s.shape[1], -1)
    ci = ALL_FEATS.index("cold")
    kgi = [ALL_FEATS.index(f"kg_{r}") for r in CONTENT_RELS] + [ALL_FEATS.index("kg_disliked")]
    for k in range(len(qs)):
        cold = Xr[k, :, ci] > 0
        if cold.any() and (~cold).any():
            c = Xr[k][:, kgi] @ wc
            pct = (rankdata(c) - 1) / max(len(c) - 1, 1)
            s[k, cold] = np.quantile(s[k, ~cold], pct[cold])
    return s.ravel()


def train(X, y, groups, cols, leaves, seed) -> "lgb.Booster":
    import lightgbm as lgb
    nq = len(groups)
    rng = np.random.default_rng(seed)
    ho = np.zeros(nq, bool)
    ho[rng.choice(nq, nq // 10, replace=False)] = True
    rowq = np.repeat(np.arange(nq), groups)
    tr, va = ~ho[rowq], ho[rowq]
    p = {"objective": "lambdarank", "metric": "ndcg", "eval_at": [10], "learning_rate": 0.05,
         "num_leaves": leaves, "min_data_in_leaf": 200, "feature_fraction": 0.8, "bagging_fraction": 0.8,
         "bagging_freq": 1, "lambdarank_truncation_level": 20, "seed": seed, "deterministic": True,
         "num_threads": 16, "verbose": -1}
    dtr = lgb.Dataset(X[tr][:, cols], y[tr], group=groups[~ho])
    dva = lgb.Dataset(X[va][:, cols], y[va], group=groups[ho])
    return lgb.train(p, dtr, 3000, valid_sets=[dva],
                     callbacks=[lgb.early_stopping(100, verbose=False), lgb.log_evaluation(0)])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-runs", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    games = pd.read_csv(PROC / "games.csv")
    ix = {int(a): i for i, a in enumerate(games["appid"])}
    release_ts = np.array([ts(d) for d in games["release_date"]], dtype=float)
    kg = KGIndex(PROC / "kg")
    inter = pd.read_csv(PROC / "interactions.csv.gz", dtype={"author_steamid": str, "recommendationid": str},
                        usecols=["recommendationid", "author_steamid", "appid", "timestamp_created", "period",
                                 "label", "author_playtime_at_review"])
    hist = inter[inter["period"] == "history"].copy()
    hp_ = hist[hist["label"] == 1]
    playtime = dict(zip(zip(hp_["author_steamid"], hp_["appid"]), hp_["author_playtime_at_review"].fillna(0)))
    cut = ts(CUT)
    pre = hist[hist["timestamp_created"] < cut]
    win_pre = [f"{y}Q{k}" for y in (2023, 2024) for k in range(1, 5)]
    m_pre = build_models("pre", pre[pre["label"] == 1], ix, win_pre, cfg)
    m_full = build_models("full", hp_, ix, win_pre + ["2025Q1", "2025Q2"], cfg)
    fb_pre = builder(m_pre, kg, ix, playtime, release_ts)
    fb_full = builder(m_full, kg, ix, playtime, release_ts)

    # pseudo-questions inside the history period (same construction as scripts.train_kg_scorer)
    qf = OUT / "train_questions.jsonl"
    if qf.exists():
        train_q = [json.loads(l) for l in qf.open()]
    else:
        h = hist.copy()
        h["period"] = np.where(h["timestamp_created"] < cut, "history", "pseudo")
        n_pre = pre.groupby("author_steamid").size()
        elig = set(n_pre[n_pre >= cfg["min_history_reviews"]].index)
        tg = first_liked(h[(h["period"] == "pseudo") & h["author_steamid"].isin(elig)])
        rng = np.random.default_rng([cfg["seed"], 98])
        tg = sample_users(tg, N_TRAIN_USERS, rng)
        train_q = build_questions(tg, h, games, cfg["n_negatives"], rng, "train")
        with qf.open("w") as f:
            for q in train_q:
                f.write(json.dumps(q) + "\n")
    log(f"train questions {len(train_q)}")
    Xtr = feats("train", train_q, fb_pre)
    ytr = np.concatenate([[c == q["target"] for c in q["candidates"]] for q in train_q]).astype(int)
    gtr = np.array([len(q["candidates"]) for q in train_q])
    qs = {s: [json.loads(l) for l in (PROC / "questions" / f"{s}.jsonl").open()] for s in SETS}
    Xev = {s: feats(s, qs[s], fb_full) for s in SETS}

    W = json.loads((PROC / "kg/scorer_weights.json").read_text())["weights"]
    wc = np.array([W[r] for r in CONTENT_RELS] + [W["disliked_content"]])
    sel_f = OUT / "selection.json"

    def fit_eval(variant, leaves, sets):
        cols = [ALL_FEATS.index(f) for f in VARIANTS[variant]]
        bst = train(Xtr, ytr, gtr, cols, leaves, cfg["seed"])
        res, raw = {"best_iteration": bst.best_iteration}, {}
        for s in sets:
            sc = bst.predict(Xev[s][:, cols], num_iteration=bst.best_iteration)
            raw[s] = sc
            res[s] = {"raw": ndcg_hr(scores_to_ranks(qs[s], sc)),
                      "cold_placed": ndcg_hr(scores_to_ranks(qs[s], cold_place(qs[s], sc, Xev[s], wc)))}
        return bst, res, raw

    if not args.write_runs:
        sel = {"grid": {}}
        for variant in ("full", "full_ctx"):
            for leaves in LEAVES:
                _, res, _ = fit_eval(variant, leaves, ["valid", "coldstart_valid"])
                sel["grid"][f"{variant}/L{leaves}"] = res
                log(variant, leaves, json.dumps(res))
        best = max(sel["grid"], key=lambda k: max(sel["grid"][k]["valid"][m]["NDCG@10"] for m in ("raw", "cold_placed")))
        r = sel["grid"][best]
        cold = max(("raw", "cold_placed"), key=lambda m: r["coldstart_valid"][m]["NDCG@10"])
        sel.update(selected=best, cold_handling=cold)
        sel_f.write_text(json.dumps(sel, indent=2))
        log("selected", best, cold)
        return

    from src.eval.metrics import rank_of, summarize
    sel = json.loads(sel_f.read_text())
    leaves = int(sel["selected"].split("/L")[1])
    sel["final"] = {**FINAL, "num_leaves": leaves, "note": "see REVISION in scripts/train_hybrid.py"}
    sel_f.write_text(json.dumps(sel, indent=2))
    for name, var, cold_h in RUN_SPECS:
        bst, res, raw = fit_eval(var, leaves, SETS)
        bst.save_model(str(OUT / f"{name}.txt"), num_iteration=bst.best_iteration)
        log(name, json.dumps(res))
        for s in SETS:
            sc = raw[s] if cold_h == "raw" else cold_place(qs[s], raw[s], Xev[s], wc)
            sc = sc.reshape(len(qs[s]), -1)
            ranks = []
            with (PROC / "runs" / f"{s}_{name}.jsonl").open("w") as f:
                for q, row in zip(qs[s], sc):
                    rk = [q["candidates"][i] for i in np.argsort(-row, kind="stable")]
                    ranks.append(rank_of(q["target"], rk))
                    f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": ranks[-1],
                                        "ranking": rk[:10]}) + "\n")
            (PROC / "runs" / f"{s}_{name}.summary.json").write_text(json.dumps(
                {"set": s, "method": name, "metrics": summarize(ranks), "variant": var, "num_leaves": leaves,
                 "cold_handling": cold_h, "best_iteration": bst.best_iteration}, indent=2))
    # B2c EASE runs (full-history model, lambda chosen on valid)
    pop = true_positive_counts(ROOT / "data/raw/review_counts.jsonl")
    e = EASE(hp_, EASE_LAMBDA)
    for s in SETS:
        ranks = []
        with (PROC / "runs" / f"{s}_ease.jsonl").open("w") as f:
            for q in qs[s]:
                rk = e.ranking(q, pop)
                ranks.append(rank_of(q["target"], rk))
                f.write(json.dumps({"qid": q["qid"], "target": q["target"], "rank": ranks[-1],
                                    "ranking": rk[:10]}) + "\n")
        (PROC / "runs" / f"{s}_ease.summary.json").write_text(json.dumps(
            {"set": s, "method": "ease", "metrics": summarize(ranks), "lambda": EASE_LAMBDA}, indent=2))
        log(s, "ease", summarize(ranks)["NDCG@10"])
    log("HYBRID_DONE")


if __name__ == "__main__":
    main()
