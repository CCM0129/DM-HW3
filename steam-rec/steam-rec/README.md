# Steam Game Recommendation with Knowledge Graphs (NYCU Data Mining HW3)

> Work in progress. Stage 1: data collection (pilot).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # optionally fill in STEAM_API_KEY
```

> Project context and design decisions: see `CLAUDE.md`. Assignment spec: `docs/HW3_spec.pdf`.

## Stage 1 — Pilot crawl

```bash
python -m scripts.pilot --probe-only    # 1. check which review API works (a few seconds)
python -m scripts.pilot --n-games 5     # 2. tiny smoke test
python -m scripts.pilot                 # 3. full pilot: 100 random games from the top-2,000 pool
```

- Config: `configs/crawl.yaml` (time range, per-quarter cap, rate limits).
- Resumable: if interrupted, run the same command again; finished (game, quarter) pairs are skipped.
- Outputs: `data/raw/reviews_pilot/<appid>.jsonl`, `pilot_stats.md`, `pilot_stats.json`, `pilot.log`.

### Data sources

| Source | Endpoint | Used for |
|---|---|---|
| Steam reviews | `IUserReviewsService/GetAppReviews` (fallback: `/appreviews/<appid>?json=1`) | user–game interactions with timestamps |
| SteamSpy | `steamspy.com/api.php?request=all` | candidate game list (by owners) |

Requests are sequential and rate-limited (default 1 s between Steam requests, 61 s between SteamSpy `all` pages).

## Tests

```bash
python tests/test_crawl_mock.py   # offline, mocks the Steam API
```
