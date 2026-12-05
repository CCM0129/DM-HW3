"""Stage 7: explanation quality for a ranker's top-10 (outputs of scripts.run_explain; --ranker
hybrid = Ours-H, default; kgscore = the first run under data/processed/explain/kgscore/).

    python -m scripts.eval_explain --set test            # grounding (CPU) + LLM judge (GPU)
    python -m scripts.eval_explain --set test --no-judge # grounding only

1) Grounding (automatic): KG entity labels mentioned in a reason are matched against the KG.
   supported  = the entity is linked to the recommended game
   personal   = the entity is linked to the game AND to one of the user's history games
   hist_ref   = the reason names one of the user's history games
2) LLM-as-judge (same Qwen3-8B, temperature 0): per user the three reason sets (kg / text /
   names) are shown anonymised as A/B/C in a seeded random order with the user's history;
   the judge scores each set 1-5 on personalisation and on specificity. Self-preference and
   position effects are limited by anonymisation and random order; disclosed as a limitation.
Outputs data/processed/explain/<set>_eval.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml

from src.rec.kg_index import KGIndex

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
VARIANTS = ["kg", "text", "names"]

JUDGE_SYSTEM = "You are a careful evaluator of recommendation explanations."
JUDGE_SCHEMA = {"type": "object", "properties": {
    k: {"type": "object", "properties": {"personalization": {"type": "integer", "minimum": 1, "maximum": 5},
                                         "specificity": {"type": "integer", "minimum": 1, "maximum": 5}},
        "required": ["personalization", "specificity"], "additionalProperties": False}
    for k in "ABC"}, "required": list("ABC"), "additionalProperties": False}


def grounding(rows: dict, qs: dict, kg: KGIndex) -> dict:
    lab2ent = defaultdict(set)
    for g, fs in kg.facts.items():
        for e, (_, lab) in fs.items():
            if len(lab) >= 4:
                lab2ent[lab.lower()].add(e)
    names = {n.lower() for n in kg.names.values()}
    pat = re.compile(r"(?<![\w])(" + "|".join(re.escape(l) for l in sorted(lab2ent, key=len, reverse=True))
                     + r")(?![\w])", re.I)
    out = defaultdict(list)
    for qid, r in rows.items():
        q = qs[qid]
        hist = [h["appid"] for h in q["history"]]
        hf = set().union(*(kg.facts.get(h, {}).keys() for h in hist)) if hist else set()
        hnames = [kg.name(h).lower() for h in hist]
        for a, reason in zip(r["recs"], r["reasons"]):
            if not reason:
                out["missing"].append(1)
                continue
            out["missing"].append(0)
            low = reason.lower()
            found = {m.group(1).lower() for m in pat.finditer(reason)} - names
            cf = set(kg.facts.get(a, {}))
            for l in found:
                out["supported"].append(bool(lab2ent[l] & cf))
                out["personal"].append(bool(lab2ent[l] & cf & hf))
            out["hist_ref"].append(any(n in low for n in hnames))
            out["words"].append(len(reason.split()))
    return {"missing_rate": float(np.mean(out["missing"])),
            "entity_mentions_per_reason": len(out["supported"]) / max(1, len(out["hist_ref"])),
            "supported_rate": float(np.mean(out["supported"])) if out["supported"] else None,
            "personal_rate": float(np.mean(out["personal"])) if out["personal"] else None,
            "history_game_named_rate": float(np.mean(out["hist_ref"])),
            "avg_words": float(np.mean(out["words"]))}


def judge(rows: dict[str, dict], qs: dict, kg: KGIndex, seed: int) -> dict:
    from vllm import SamplingParams
    from src.rec.llm import LLMRanker
    try:
        from vllm.sampling_params import StructuredOutputsParams
        sp = SamplingParams(temperature=0, max_tokens=200, seed=seed,
                            structured_outputs=StructuredOutputsParams(json=JUDGE_SCHEMA))
    except ImportError:
        from vllm.sampling_params import GuidedDecodingParams
        sp = SamplingParams(temperature=0, max_tokens=200, seed=seed, guided_decoding=GuidedDecodingParams(json=JUDGE_SCHEMA))
    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    ranker = LLMRanker(cfg["llm"]["model"], seed=seed)
    qids = sorted(set.intersection(*(set(rows[v]) for v in VARIANTS)))
    texts, perms = [], []
    for qid in qids:
        q = qs[qid]
        rng = np.random.default_rng([seed, int(qid.split("-")[-1])])
        perm = [VARIANTS[i] for i in rng.permutation(3)]
        perms.append(perm)
        liked = "; ".join(kg.name(h["appid"]) for h in q["history"] if h["liked"]) or "(none)"
        disliked = "; ".join(kg.name(h["appid"]) for h in q["history"] if not h["liked"])
        recs = rows[VARIANTS[0]][qid]["recs"]
        blocks = []
        for letter, v in zip("ABC", perm):
            rs = rows[v][qid]["reasons"]
            blocks.append(f"[Explanation set {letter}]\n" + "\n".join(
                f"{i}. {kg.name(a)}: {rs[i - 1] or '(missing)'}" for i, a in enumerate(recs, 1)))
        user = (f"[User] Liked on Steam: {liked}" + (f"\nDisliked: {disliked}" if disliked else "") +
                "\n\nThe same 10 games were recommended to this user. Three explanation sets were "
                "written for them:\n\n" + "\n\n".join(blocks) +
                "\n\n[Task] Rate each set from 1 (poor) to 5 (excellent) on:\n"
                "- personalization: does it connect each game to THIS user's own history?\n"
                "- specificity: does it give concrete, informative reasons rather than generic praise?\n"
                'Answer as JSON: {"A": {"personalization": n, "specificity": n}, "B": {...}, "C": {...}}')
        texts.append(ranker.chat_text(JUDGE_SYSTEM, user))
    outs = ranker.llm.generate(texts, sp)
    sc = {v: defaultdict(list) for v in VARIANTS}
    pos = {k: defaultdict(list) for k in "ABC"}
    bad = 0
    for o, perm in zip(outs, perms):
        try:
            d = json.loads(o.outputs[0].text)
        except json.JSONDecodeError:
            bad += 1
            continue
        for letter, v in zip("ABC", perm):
            for k in ("personalization", "specificity"):
                sc[v][k].append(d[letter][k])
                pos[letter][k].append(d[letter][k])
    res = {v: {k: float(np.mean(x)) for k, x in sc[v].items()} for v in VARIANTS}
    res["position_means"] = {l: {k: float(np.mean(x)) for k, x in pos[l].items()} for l in "ABC"}
    res["n"] = len(qids) - bad
    res["invalid"] = bad
    # paired bootstrap kg - text on personalization
    a, b = np.array(sc["kg"]["personalization"]), np.array(sc["text"]["personalization"])
    if len(a) == len(b) and len(a):
        idx = np.random.default_rng(0).integers(0, len(a), (1000, len(a)))
        d = (a - b)[idx].mean(1)
        res["kg_minus_text_personalization"] = [float((a - b).mean()), float(np.percentile(d, 2.5)),
                                                float(np.percentile(d, 97.5))]
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="test")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--ranker", default="hybrid", choices=["hybrid", "kgscore"])
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "configs/eval.yaml").read_text())
    kg = KGIndex(PROC / "kg")
    qs = {q["qid"]: q for q in map(json.loads, (PROC / "questions" / f"{args.set}.jsonl").open(encoding="utf-8"))}
    from scripts.run_explain import explain_dir
    xd = explain_dir(args.ranker)
    rows = {v: {r["qid"]: r for r in map(json.loads, (xd / f"{args.set}_{v}.jsonl").open(encoding="utf-8"))}
            for v in VARIANTS}
    res = {"grounding": {v: grounding(rows[v], qs, kg) for v in VARIANTS}}
    print(json.dumps(res, indent=1), flush=True)
    if not args.no_judge:
        res["judge"] = judge(rows, qs, kg, cfg["seed"])
        print(json.dumps(res["judge"], indent=1), flush=True)
    (xd / f"{args.set}_eval.json").write_text(json.dumps(res, indent=2))
    print("EVAL_EXPLAIN_DONE", flush=True)


if __name__ == "__main__":
    main()
