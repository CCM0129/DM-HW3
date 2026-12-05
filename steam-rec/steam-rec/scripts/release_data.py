"""Build the public dataset release (data/release/), with Steam user ids replaced by salted hashes.

    python -m scripts.release_data

Privacy rules:
  - author_steamid / question "user" -> sha256(salt + steamid)[:16]. The salt is DATA_SALT in .env
    (generated on first run, never committed), so ids cannot be recovered by hashing known
    steamids. The same user gets the same hash in every file.
  - recommendationid (a public Steam review id, which links to the reviewer's profile) is
    replaced by an order-preserving 9-digit index over the capped + cold-start crawls, so
    tie-breaks that sort by it give the same order.
  - review text is never released; only (user hash, game, time, label, playtime, language).
Row order is kept, so CF models that index users by first appearance are unchanged.
The layout mirrors data/processed and data/raw (copy release/processed/* to data/processed/
and release/raw/* to data/raw/ to rerun Stage 4 onwards).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path

import pandas as pd
import yaml

from scripts.build_questions import load_coldstart_reviews

ROOT = Path(__file__).resolve().parents[1]
PROC, RAW, OUT = ROOT / "data/processed", ROOT / "data/raw", ROOT / "data/release"
STEAMID = re.compile(r"7656119\d{10}")
PART_ROWS = 1_200_000


def salt() -> str:
    env = ROOT / ".env"
    text = env.read_text() if env.exists() else ""
    m = re.search(r"^DATA_SALT=(\S+)$", text, re.M)
    if m:
        return m.group(1)
    s = secrets.token_hex(32)
    with env.open("a") as f:
        f.write(("" if text.endswith("\n") or not text else "\n") +
                "# salt for hashing steamids in the public dataset (scripts/release_data.py); never commit\n"
                f"DATA_SALT={s}\n")
    return s


def main() -> None:
    S = salt()
    cache: dict[str, str] = {}

    def h(uid) -> str:
        uid = str(uid)
        if uid not in cache:
            cache[uid] = hashlib.sha256((S + uid).encode()).hexdigest()[:16]
        return cache[uid]

    for d in ("processed", "raw"):          # keep data/release/README.md (hand-written dataset card)
        if (OUT / d).exists():
            shutil.rmtree(OUT / d)
    (OUT / "processed/questions").mkdir(parents=True)
    (OUT / "processed/hybrid").mkdir(parents=True)
    (OUT / "raw").mkdir(parents=True)

    # interactions: capped crawl (all methods) + uncapped cold-start crawl (cold-start questions only)
    inter = pd.read_csv(PROC / "interactions.csv.gz", dtype={"author_steamid": str, "recommendationid": str})
    games = pd.read_csv(PROC / "games.csv")
    split = yaml.safe_load((ROOT / "configs/crawl.yaml").read_text(encoding="utf-8"))["split"]
    cold = load_coldstart_reviews(set(games.loc[games["cold_start"], "appid"]), split)
    rid = sorted(set(inter["recommendationid"]) | set(cold["recommendationid"]))   # string order, as used
    rmap = {r: f"{i:09d}" for i, r in enumerate(rid)}
    for df, name in [(inter, "interactions.csv.gz"), (cold, "interactions_coldstart.csv.gz")]:
        df = df.copy()
        df["recommendationid"] = df["recommendationid"].map(rmap)
        df["author_steamid"] = df["author_steamid"].map(h)
        if name == "interactions.csv.gz":   # > 50 MB: GitHub-friendly parts, header in part 1 only;
            for i, start in enumerate(range(0, len(df), PART_ROWS)):   # `cat` the parts back together
                df.iloc[start:start + PART_ROWS].to_csv(OUT / "processed" / f"{name}.part{i + 1}", index=False,
                                                        header=i == 0, compression={"method": "gzip", "mtime": 0})
        else:
            df.to_csv(OUT / "processed" / name, index=False, compression={"method": "gzip", "mtime": 0})
        print(name, len(df), flush=True)
    for f in ("games.csv", "clean_stats.json"):
        shutil.copy(PROC / f, OUT / "processed" / f)

    # questions (user -> hash) and the Ours-H training pseudo-questions
    for p in sorted((PROC / "questions").glob("*.jsonl")):
        with p.open() as fi, (OUT / "processed/questions" / p.name).open("w") as fo:
            for q in map(json.loads, fi):
                fo.write(json.dumps({**q, "user": h(q["user"])}) + "\n")
    shutil.copy(PROC / "questions/questions_stats.json", OUT / "processed/questions/")
    with (PROC / "hybrid/train_questions.jsonl").open() as fi, \
            gzip.GzipFile(OUT / "processed/hybrid/train_questions.jsonl.gz", "w", mtime=0) as fo:
        for q in map(json.loads, fi):
            fo.write((json.dumps({**q, "user": h(q["user"])}) + "\n").encode())

    # runs and explanations contain no user ids: copied as they are (gzipped)
    for sub in ("runs", "explain", "explain/kgscore"):
        d = OUT / "processed" / sub
        d.mkdir(parents=True, exist_ok=True)
        for p in sorted((PROC / sub).glob("*.json*")):
            if p.suffix == ".jsonl":
                with p.open("rb") as fi, gzip.GzipFile(d / (p.name + ".gz"), "w", mtime=0) as fo:
                    shutil.copyfileobj(fi, fo)
            else:
                shutil.copy(p, d / p.name)

    # game-level raw metadata (needed to rebuild the KG and the popularity signals)
    for f in ("pool.json", "pool_summary.json", "steamspy_all.json", "steamspy_tags.jsonl", "wikidata.json",
              "review_counts.jsonl", "review_counts_eval.jsonl"):
        shutil.copy(RAW / f, OUT / "raw" / f)
    with (RAW / "appdetails.jsonl").open("rb") as fi, gzip.GzipFile(OUT / "raw/appdetails.jsonl.gz", "w", mtime=0) as fo:
        shutil.copyfileobj(fi, fo)

    # safety check: no raw steamid anywhere in the release
    for p in OUT.rglob("*"):
        if p.is_file() and p.name != "README.md":
            data = gzip.open(p).read() if p.suffix == ".gz" or ".gz.part" in p.name else p.read_bytes()
            assert not STEAMID.search(data.decode("utf-8", "ignore")), f"raw steamid in {p}"
    assert len(set(cache.values())) == len(cache), "hash collision"
    sizes = {str(p.relative_to(OUT)): round(p.stat().st_size / 2**20, 1) for p in sorted(OUT.rglob("*")) if p.is_file()}
    print(json.dumps({k: v for k, v in sizes.items() if v >= 1}, indent=1))
    print("total MB", round(sum(sizes.values()), 1), "users hashed", len(cache))


if __name__ == "__main__":
    main()
