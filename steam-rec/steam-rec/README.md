# Steam Game Recommendation with a Content Knowledge Graph (NYCU Data Mining HW3)

**Task.** Given a Steam user's past reviews (liked / disliked games), rank 50 candidate games
(1 hidden target + 49 sampled negatives) and return a top-10 list with one reason per game.

**Research question.** Under the same candidates, does turning Steam store metadata into a
structured knowledge graph (KG) improve recommendations, especially for **new games with no
interactions** (cold start), and does it make the **reasons** more faithful and personal?

**Main method, Ours-H.**
1. A LightGBM LambdaRank model combines KG content features (shared developer, series, genre,
   tags, … weighted by IDF) with collaborative-filtering features (co-like cosine, ItemKNN,
   EASE, BPR).
2. Games with no interactions are placed by their KG content score instead.
3. An LLM (Qwen3-8B-FP8, temperature 0) writes one reason per recommended game from the KG
   paths that link the game to the user's history.

Team notes for writing the paper and slides (in Chinese): [`docs/HANDOFF.md`](docs/HANDOFF.md).

## Main results (test set, run once)

The test set has 2,000 users (2026 H1). Cold-start questions come from a separate set of
2,000 users whose target is a game released after the history period. Reranking uses the
sampled 1+49 candidates. Full-catalogue ranking (about 1,400 games) is a robustness check.

| Method | HR@10 | NDCG@10 | Cold-start HR@10 | Full-catalogue HR@20 |
|---|---|---|---|---|
| B1 MostPop | 0.133 | 0.055 | 0.000 | 0.005 |
| B2 BPR-MF | 0.503 | 0.282 | 0.000 | 0.104 |
| B2b ItemKNN | 0.502 | 0.281 | 0.003 | 0.110 |
| B2c EASE | 0.511 | 0.290 | 0.000 | 0.116 |
| B5 KG-overlap (no learning) | 0.400 | 0.217 | 0.348 | 0.071 |
| B3 LLM rerank, names only | 0.392 | 0.202 | 0.294 | — |
| B4 LLM rerank, metadata text | 0.424 | 0.219 | **0.473** | — |
| LLM rerank, KG paths | 0.367 | 0.180 | 0.389 | — |
| KG scorer (cold-start fallback of Ours-H) | 0.501 | 0.286 | 0.406 | 0.113 |
| **Ours-H** | **0.558** | **0.323** | 0.406 | **0.126** |
| Ours-H without KG features | 0.543 | 0.308 | 0.406 | 0.118 |

- **Ours-H vs. baselines.** NDCG@10 differences, with 95% paired bootstrap CIs:
  - vs. BPR: +0.040 [0.028, 0.052]
  - vs. EASE: +0.033 [0.024, 0.042]
  - vs. Ours-H without KG features: +0.015 [0.008, 0.022]
  - In full-catalogue ranking Ours-H still beats BPR, but ties EASE: +0.003 [−0.000, 0.006].
- **Cold start.** All CF methods score 0 on new games. Content from the KG lets them be
  recommended.
- **Reasons, manual check.** 50 recommendations, 3 reasons each, blinded:

  | LLM input | Supported by the data | Personal |
  |---|---|---|
  | KG paths | 0.72 | 1.00 |
  | Metadata text | 0.12 | 0.40 |
  | Names only | 0.34 | 0.64 |

  The automatic grounding check and an LLM judge rank the three inputs the same way.

Full tables with CIs, slices, coverage and costs: [`results/`](results/) (see
[Result files](#result-files)).

## Repository layout

```
configs/            crawl.yaml (time range, caps, rate limits), eval.yaml (split, seeds, settings)
src/crawl/          Steam review / appdetails / SteamSpy clients (sequential, rate-limited, resumable)
src/data/           cleaning rules
src/eval/           question building, metrics (HR, NDCG, MRR, bootstrap CI)
src/kg/             KG schema, Wikidata SPARQL
src/rec/            KG index, KG scorer, baselines (MostPop, BPR-MF, EASE), Ours-H features,
                    LLM prompts / reranking / explanations
src/analysis/       pilot statistics, reason grounding
scripts/            one entry point per pipeline step (see below)
data/processed/kg/  the KG (triples, game names, co_liked_with edges, scorer weights); no user data
results/            generated reports (copied from data/processed/report/)
annotations/        blinded manual check of the reasons (sheet, key, labels, scores)
docs/               assignment spec, team hand-off notes
```

## Setup

```bash
# Crawling only (Python ≥ 3.10)
pip install -r requirements.txt
cp .env.example .env          # STEAM_API_KEY is optional; never commit .env

# Everything else (Python 3.12, needs a CUDA GPU only for the LLM steps)
conda create -n steamrec python=3.12 && conda activate steamrec
pip install -r requirements-llm.txt      # vLLM (brings torch), LightGBM, scikit-learn, openpyxl
hf download Qwen/Qwen3-8B-FP8
```

Run every command from this directory (`steam-rec/steam-rec/`). Every random step has a fixed
seed (`configs/eval.yaml`). Crawlers and long jobs can be resumed by re-running them.

## Pipeline

| Step | Command | Output |
|---|---|---|
| 1. Crawl metadata + reviews (≈ 12 h, 51k requests) | `python -m scripts.crawl_full` | `data/raw/` |
| | `python -m scripts.crawl_tags` | SteamSpy tags |
| | `python -m scripts.crawl_counts` (`--eval-periods` for evaluation weights only) | true review counts per quarter |
| 2. Clean | `python -m scripts.clean` | `data/processed/interactions.csv.gz`, `games.csv` |
| 3. Questions | `python -m scripts.crawl_coldstart` then `python -m scripts.build_questions` | `data/processed/questions/*.jsonl` |
| 4. KG | `python -m scripts.build_kg` | `data/processed/kg/` |
| 5. KG scorer | `python -m scripts.train_kg_scorer` | co_liked edges + weights |
| 6. Baselines | `python -m scripts.run_baselines`; `python -m scripts.run_kg_overlap --set <set>` | `data/processed/runs/` |
| 7. Ours-H + EASE | `python -m scripts.train_hybrid` (select on valid), then `--write-runs` | runs + `data/processed/hybrid/` |
| 8. LLM reranking (GPU) | `python -m scripts.run_llm --set test --runs names kga:3 texta:3` | runs |
| 9. Reasons (GPU) | `python -m scripts.run_explain --set test`; `python -m scripts.eval_explain --set test` | `data/processed/explain/` |
| 10. Reports | `report`, `eval_full_catalogue`, `cases`, `tag_sensitivity`, `build_cost`, `prompt_example` (each `python -m scripts.<name>`) | `data/processed/report/` |
| 11. Manual check | `make_manual_sheet` → label `annotations/manual_check.xlsx` → `score_manual` | `annotations/` |
| 12. Public dataset | `python -m scripts.release_data` (salt in `.env` as `DATA_SALT`) | `data/release/` |

`--set` takes `valid`, `test` or `coldstart` (`run_kg_overlap` also takes `coldstart_valid`). Valid sets were used for every
design choice. The test sets were run once (see [Disclosures](#disclosures)).

## Data

| Item | Value |
|---|---|
| Source | Steam `IUserReviewsService/GetAppReviews` (reviews with timestamps), store `appdetails`, SteamSpy tags, Wikidata |
| Period | 2023-01-01 to 2026-06-30 (UTC); history < 2025-07-01, valid 2025 H2, test 2026 H1 |
| Games | 1,411 (SteamSpy pool with ≥ 200 reviews) |
| Clean reviews | 3,372,049 from 2,587,954 users; 86.9% positive |
| Positive | `voted_up` = liked; disliked games stay in the history as negatives |
| KG | 30,101 triples, 2,775 entities, 10 content relations + `co_liked_with` |
| Cold-start games | Hollow Knight: Silksong, Mewgenics, Final Fantasy Tactics: The Ivalice Chronicles (0 history reviews) |

**Public dataset:** [`data/release/`](data/release/) (≈ 124 MB). See its
[README](data/release/README.md) for files, schemas and how to restore them.
- Every Steam user id is replaced by a salted SHA-256 hash; the salt is secret.
- Steam review ids are re-indexed, keeping their order.
- Review texts are not released.
- It includes the interactions, all evaluation questions, every method's ranking, all LLM
  reasons, and the game-level metadata used to build the KG.
- Hashing keeps row order, so CF models rebuilt from the release are identical (checked on the
  `co_liked_with` edges).
- Raw crawls (with review text and real ids) stay private.

## Result files

| File | Content |
|---|---|
| `results/tables.md` | Main tables for every set: HR@10 / NDCG@10 / MRR with CIs, Δ vs Ours-H, popularity-weighted metrics, slices (history length, long tail, new releases), coverage, per-game cold-start results, LLM cost |
| `results/full_catalogue.md` | Full-catalogue ranking |
| `results/tag_sensitivity.md` | All results with every SteamSpy tag edge removed |
| `results/cases.md` | Cases C1–C4 (helps / hurts / cold start / loses) and error patterns over all test questions |
| `results/build_cost.md` | Build and inference time and tokens of every component |
| `results/examples.md` | One game after processing, one Ours-H feature row, a full explanation prompt with its output |
| `data/processed/kg/example.md`, `kg_stats.json` | KG examples and per-relation coverage |
| `annotations/manual_check_results.json` | Manual check scores |

`results/` is a copy of `data/processed/report/`; regenerate the reports, then copy them again.

## Disclosures

1. **Cold placement.** The KG scorer's cold-start placement was added after the first test run.
   The test run showed cold-start games all ranked last because their scores were on the wrong
   scale. The fix has no parameters and was checked on a new `coldstart_valid` set. The version
   before the fix is reported as `kgscore_nocold`.
2. **Ours-H revision.** Valid selection first chose a variant with popularity / release-age
   features and raw cold-start scores. Two valid-side checks showed it exploited the sampling
   protocol:
   - popularity-weighted HR@10 0.442 vs 0.565;
   - full-catalogue cold-start HR@20 0.044 vs 0.096.

   It was replaced after its test run had already been made. The replaced version is reported
   as `hybrid_ctx`.
3. **Tags are a current snapshot.** SteamSpy tags include votes cast during the valid and test
   periods. `results/tag_sensitivity.md` removes all of them:
   - Ours-H still beats BPR (+0.030) and EASE (+0.022);
   - the gain of the KG features over Ours-H without KG falls to +0.004 [−0.001, 0.010]
     (not significant).
4. **Pool selection.** The game pool was selected by SteamSpy's lifetime review counts.
   Popularity features and MostPop use only history-period counts.
