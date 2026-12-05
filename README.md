# DM-HW3: Steam Game Recommendation with a Content Knowledge Graph

NYCU Data Mining, HW3. All code, data and documentation are in [`steam-rec/steam-rec/`](steam-rec/steam-rec/).

- **Overview, results, setup, pipeline, data:** [`steam-rec/steam-rec/README.md`](steam-rec/steam-rec/README.md)
- **Result reports:** [`steam-rec/steam-rec/results/`](steam-rec/steam-rec/results/)
- **Dataset (user ids salted-hashed):** [`steam-rec/steam-rec/data/release/`](steam-rec/steam-rec/data/release/)
- **Team hand-off notes for the paper and slides (Chinese):** [`steam-rec/steam-rec/docs/HANDOFF.md`](steam-rec/steam-rec/docs/HANDOFF.md)

**Results on the test set (2,000 users, 2026 H1).**
- **Ours-H.** Ours-H is a LightGBM LambdaRank hybrid of KG content features and CF features.
  It reaches NDCG@10 0.323, against 0.282 for BPR-MF and 0.290 for EASE.
- **New games.** On games released after the training period, every CF baseline scores
  HR@10 0; Ours-H scores 0.406.
- **Reasons.** When the LLM writes reasons from KG paths, a blinded manual check finds 72% of
  them supported by the data and 100% personal. The figures are 12% / 40% for reasons written
  from metadata text, and 34% / 64% for reasons written from names only.
