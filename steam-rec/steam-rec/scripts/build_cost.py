"""Stage 7: build and inference cost of every component (CPU wall clock; nothing is written
except the report).  i7-14700 (28 threads), 16 GB RAM visible to WSL.

    python -m scripts.build_cost       -> data/processed/report/build_cost.{md,json}

Data collection (Steam API, ~51k requests) and the LLM costs are taken from the logs /
summaries, not re-run.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
RAW = ROOT / "data/raw"


def main() -> None:
    import lightgbm as lgb
    import torch
    from scripts.build_kg import TOP_K_TAGS
    from scripts.train_hybrid import FINAL, builder, cold_place, train
    from src.crawl.appdetails import load_appdetails
    from src.kg.build import build_triples
    from src.kg.wikidata import fetch_wikidata
    from src.rec.baselines import BPRMF, EASE
    from src.rec.hybrid import ALL_FEATS, VARIANTS, cosine_matrix
    from src.rec.kg_index import KGIndex
    from src.rec.kg_scorer import CONTENT_RELS, KGScorer

    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    T: dict[str, float] = {}

    def tick(name, t0):
        T[name] = round(time.time() - t0, 2)
        print(f"{name}: {T[name]} s", flush=True)

    t0 = time.time()
    pool = json.loads((RAW / "pool.json").read_text(encoding="utf-8"))
    details = {a: r["data"] for a, r in load_appdetails(RAW / "appdetails.jsonl").items() if r["data"]}
    tags = {int(r["appid"]): r["tags"] for r in map(json.loads, (RAW / "steamspy_tags.jsonl").open())}
    wikidata = fetch_wikidata([p["appid"] for p in pool], RAW / "wikidata.json")   # cached
    triples = build_triples(pool, details, tags, wikidata, TOP_K_TAGS)
    tick("KG triples from cached metadata", t0)
    t0 = time.time()
    kg = KGIndex(PROC / "kg")
    tick("KG index (IDF, facts)", t0)

    games = pd.read_csv(PROC / "games.csv")
    ix = {int(a): i for i, a in enumerate(games["appid"])}
    inter = pd.read_csv(PROC / "interactions.csv.gz", dtype={"author_steamid": str},
                        usecols=["author_steamid", "appid", "period", "label"])
    pos = inter[(inter["period"] == "history") & (inter["label"] == 1)]
    t0 = time.time()
    co = cosine_matrix(pos, ix, cfg["kg_scorer"]["min_co"])
    tick("co_liked_with edges (item cosine)", t0)
    t0 = time.time()
    EASE(pos, 3000)
    tick("EASE fit", t0)
    torch.set_num_threads(8)
    hp = json.loads((PROC / "runs/bpr_tuning_round3.json").read_text())["best"]
    t0 = time.time()
    m = BPRMF(pos, dim=hp["dim"], seed=cfg["seed"])
    opt = m.optimizer(hp["lr"])
    for _ in range(hp["epochs"]):
        m.fit_epoch(opt, hp["reg"])
    tick(f"BPR-MF fit ({hp['epochs']} epochs)", t0)

    # Ours-H: features of the cached pseudo-questions + LambdaRank training
    md_ = dict(np.load(PROC / "hybrid/models_pre.npz"))
    mf = dict(np.load(PROC / "hybrid/models_full.npz"))
    release_ts = np.array([pd.Timestamp(d, tz="UTC").timestamp() for d in games["release_date"]])
    fb_pre = builder(md_, kg, ix, {}, release_ts)
    fb = builder(mf, kg, ix, {}, release_ts)
    train_q = [json.loads(l) for l in (PROC / "hybrid/train_questions.jsonl").open()]
    t0 = time.time()
    Xtr = np.vstack([fb_pre.matrix(q, q["target_ts"]) for q in train_q]).astype(np.float32)
    tick(f"Ours-H training features ({len(train_q)} pseudo-questions)", t0)
    y = np.concatenate([[c == q["target"] for c in q["candidates"]] for q in train_q]).astype(int)
    g = np.array([len(q["candidates"]) for q in train_q])
    cols = [ALL_FEATS.index(f) for f in VARIANTS[FINAL["variant"]]]
    t0 = time.time()
    bst = train(Xtr, y, g, cols, 31, cfg["seed"])
    tick("Ours-H LambdaRank training (early stopping)", t0)

    # inference per user on the test questions (50 candidates)
    qs = [json.loads(l) for l in (PROC / "questions/test.jsonl").open()]
    W = json.loads((PROC / "kg/scorer_weights.json").read_text())["weights"]
    wc = np.array([W[r] for r in CONTENT_RELS] + [W["disliked_content"]])
    t0 = time.time()
    for q in qs:
        X = fb.matrix(q, q["target_ts"])
        cold_place([q], bst.predict(X[:, cols]), X, wc)
    T["Ours-H inference ms / user"] = round((time.time() - t0) / len(qs) * 1000, 2)
    co_d = {}
    with (PROC / "kg/co_liked.tsv").open() as f:
        next(f)
        for line in f:
            a, b, w = line.split("\t")
            co_d.setdefault(int(a), {})[int(b)] = float(w)
            co_d.setdefault(int(b), {})[int(a)] = float(w)
    ks = KGScorer(kg, co_d, W)
    t0 = time.time()
    for q in qs:
        ks.ranking(q)
    T["KG scorer inference ms / user"] = round((time.time() - t0) / len(qs) * 1000, 2)
    t0 = time.time()
    for q in qs:
        ks.top_paths(ks.ranking(q)[0], q, 3)
    T["KG path extraction ms / user (1 game)"] = round((time.time() - t0) / len(qs) * 1000, 2)

    llm = {v: json.loads((PROC / f"explain/test_{v}.summary.json").read_text()) for v in ("kg", "text", "names")}
    md = ["# Build and inference cost (generated by scripts/build_cost.py)\n",
          "CPU: i7-14700 (28 threads), WSL2, 16 GB; GPU: RTX 4090 (320 W limit), vLLM, Qwen3-8B-FP8.\n",
          "| Step | Time |", "|---|---|"]
    md += [f"| {k} | {v} {'s' if 'ms' not in k else ''} |" for k, v in T.items()]
    md += ["| Data collection (Steam APIs, ~51k requests at the polite rate) | ≈ 12 h (one-off) |"]
    md += [f"| LLM explanations, {v} prompt (10 reasons / user, batched) | {d['sec_per_user_batched']} s / user, "
           f"{d['avg_prompt_tokens']:.0f} prompt + {d['avg_output_tokens']:.0f} output tokens |" for v, d in llm.items()]
    md.append(f"\nKG: {len(triples)} triples rebuilt from cached metadata.")
    (PROC / "report/build_cost.json").write_text(json.dumps({"cpu": T, "llm": llm, "n_triples": len(triples)}, indent=1))
    (PROC / "report/build_cost.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
