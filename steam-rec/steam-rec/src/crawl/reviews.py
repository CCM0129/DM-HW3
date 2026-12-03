"""Steam user-review crawler (resumable).

Backends
--------
new : IUserReviewsService/GetAppReviews (official replacement; server-side date range)
      https://partner.steamgames.com/doc/webapi/IUserReviewsService
old : store.steampowered.com/appreviews/<appid>?json=1 (deprecated; no date filter —
      we page through "recent" and bucket locally)

Output
------
data/raw/reviews/<appid>.jsonl   one review per line (flattened)
data/raw/reviews/_state.jsonl    one line per finished (appid, window) — used to resume

Re-running after a crash may re-write part of a window; duplicates are removed later
by `recommendationid`.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from .client import PoliteClient

log = logging.getLogger(__name__)

NEW_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
OLD_URL = "https://store.steampowered.com/appreviews/{appid}"

# IUserReviewsService enums
FILTER_RECENT = 1          # k_EUserReviewsAppReviewsFilter_Recent ("most recently created")
REVIEW_TYPE_ALL = 0
PURCHASE_TYPE = {"steam": 0, "all": 1, "non_steam": 2}

KEEP_FIELDS = ["recommendationid", "language", "review", "timestamp_created",
               "timestamp_updated", "voted_up", "votes_up", "weighted_vote_score",
               "steam_purchase", "received_for_free", "refunded",
               "written_during_early_access", "primarily_steam_deck"]
AUTHOR_FIELDS = ["steamid", "num_reviews", "playtime_forever", "playtime_at_review",
                 "last_played"]


# ----------------------------------------------------------------- time windows
def to_ts(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def quarter_windows(start: str, end: str) -> list[tuple[str, int, int]]:
    """[(label, start_ts, end_ts_exclusive), ...] for each calendar quarter in [start, end)."""
    s = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    e = datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    out = []
    y, q = s.year, (s.month - 1) // 3
    while True:
        qs = datetime(y, 3 * q + 1, 1, tzinfo=timezone.utc)
        ny, nq = (y + 1, 0) if q == 3 else (y, q + 1)
        qe = datetime(ny, 3 * nq + 1, 1, tzinfo=timezone.utc)
        if qs >= e:
            break
        lo, hi = max(qs, s), min(qe, e)
        out.append((f"{y}Q{q + 1}", int(lo.timestamp()), int(hi.timestamp())))
        y, q = ny, nq
    return out


# ----------------------------------------------------------------- parsing
def flatten(appid: int, r: dict) -> dict:
    row = {"appid": appid}
    for f in KEEP_FIELDS:
        row[f] = r.get(f)
    a = r.get("author") or {}
    for f in AUTHOR_FIELDS:
        row[f"author_{f}"] = a.get(f)
    row["author_steamid"] = str(row["author_steamid"]) if row["author_steamid"] is not None else None
    row["recommendationid"] = str(row["recommendationid"])
    return row


def _unwrap(data: dict) -> dict:
    # Service interfaces wrap the payload in {"response": {...}}
    return data.get("response", data) if isinstance(data, dict) else {}


# ----------------------------------------------------------------- page fetchers
def fetch_page_new(client: PoliteClient, appid: int, lo: int, hi: int, cursor: str,
                   num: int, purchase_type: str = "all", key: str | None = None):
    payload = {
        "appid": appid,
        "filter": FILTER_RECENT,
        "languages": ["all"],
        "review_type": REVIEW_TYPE_ALL,
        "purchase_type": PURCHASE_TYPE[purchase_type],
        "num_per_page": num,
        "cursor": cursor,
        "date_range_start": lo,
        "date_range_end": hi - 1,          # inclusive on the API side (assumed); keep exclusive locally
    }
    params = {"input_json": json.dumps(payload)}   # requests URL-encodes the cursor for us
    if key:
        params["key"] = key
    data = client.get_json(NEW_URL, params)
    if data is None:
        return None
    d = _unwrap(data)
    return d.get("reviews") or [], d.get("cursor")


def fetch_page_old(client: PoliteClient, appid: int, cursor: str, num: int,
                   purchase_type: str = "all"):
    params = {"json": 1, "filter": "recent", "language": "all", "review_type": "all",
              "purchase_type": purchase_type, "num_per_page": num, "cursor": cursor}
    data = client.get_json(OLD_URL.format(appid=appid), params)
    if data is None or not data.get("success", 1):
        return None
    return data.get("reviews") or [], data.get("cursor")


# ----------------------------------------------------------------- crawler
class ReviewCrawler:
    def __init__(self, client: PoliteClient, out_dir: Path, windows, per_window_cap: int,
                 num_per_page: int = 100, purchase_type: str = "all", backend: str = "new",
                 key: str | None = None, old_max_pages: int = 300):
        self.client = client
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.windows = windows
        self.cap = per_window_cap
        self.num = num_per_page
        self.purchase_type = purchase_type
        self.backend = backend
        self.key = key
        self.old_max_pages = old_max_pages
        self.state_path = self.out_dir / "_state.jsonl"
        self.done = self._load_state()

    def _load_state(self) -> set[tuple[int, str]]:
        done = set()
        if self.state_path.exists():
            for line in self.state_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    s = json.loads(line)
                    done.add((int(s["appid"]), s["window"]))
        return done

    def _mark(self, appid: int, window: str, n: int, status: str = "ok") -> None:
        with self.state_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"appid": appid, "window": window, "n": n, "status": status}) + "\n")
        self.done.add((appid, window))

    def crawl_app(self, appid: int) -> int:
        todo = [w for w in self.windows if (appid, w[0]) not in self.done]
        if not todo:
            return 0
        with (self.out_dir / f"{appid}.jsonl").open("a", encoding="utf-8") as out:
            if self.backend == "new":
                return self._crawl_new(appid, todo, out)
            return self._crawl_old(appid, todo, out)

    def _crawl_new(self, appid, todo, out) -> int:
        total = 0
        for label, lo, hi in todo:
            cursor, got, seen = "*", 0, set()
            status = "ok"
            while got < self.cap:
                res = fetch_page_new(self.client, appid, lo, hi, cursor,
                                     min(self.num, self.cap - got), self.purchase_type, self.key)
                if res is None:
                    status = "failed"
                    break
                reviews, nxt = res
                kept = 0
                for r in reviews:
                    ts = r.get("timestamp_created") or 0
                    if lo <= ts < hi:              # defensive: re-check the window locally
                        out.write(json.dumps(flatten(appid, r), ensure_ascii=False) + "\n")
                        kept += 1
                got += kept
                if not reviews or not nxt or nxt in seen or nxt == cursor:
                    break
                seen.add(nxt)
                cursor = nxt
            self._mark(appid, label, got, status)
            total += got
        return total

    def _crawl_old(self, appid, todo, out) -> int:
        """No server-side date filter: page through newest -> oldest, bucket by window."""
        counts = {label: 0 for label, _, _ in todo}
        bounds = [(label, lo, hi) for label, lo, hi in todo]
        global_lo = min(lo for _, lo, _ in bounds)
        cursor, seen, pages, status = "*", set(), 0, "ok"
        while pages < self.old_max_pages:
            res = fetch_page_old(self.client, appid, cursor, self.num, self.purchase_type)
            pages += 1
            if res is None:
                status = "failed"
                break
            reviews, nxt = res
            oldest = None
            for r in reviews:
                ts = r.get("timestamp_created") or 0
                oldest = ts if oldest is None else min(oldest, ts)
                for label, lo, hi in bounds:
                    if lo <= ts < hi and counts[label] < self.cap:
                        out.write(json.dumps(flatten(appid, r), ensure_ascii=False) + "\n")
                        counts[label] += 1
                        break
            all_full = all(c >= self.cap for c in counts.values())
            if (not reviews or not nxt or nxt in seen or all_full
                    or (oldest is not None and oldest < global_lo)):
                break
            seen.add(nxt)
            cursor = nxt
        if pages >= self.old_max_pages:
            status = "truncated"
            log.warning("app %d hit old_max_pages=%d; older windows may be incomplete",
                        appid, self.old_max_pages)
        for label in counts:
            self._mark(appid, label, counts[label], status)
        return sum(counts.values())


# ----------------------------------------------------------------- backend probe
def probe_backend(client: PoliteClient, key: str | None = None,
                  appid: int = 1145360) -> str:
    """Try the new endpoint once on a known game (Hades); fall back to the old one."""
    lo, hi = to_ts("2025-01-01"), to_ts("2025-02-01")
    res = fetch_page_new(client, appid, lo, hi, "*", 5, "all", key)
    if res is not None and res[0]:
        r = res[0][0]
        log.info("new backend OK: %d reviews, first ts=%s, author keys=%s",
                 len(res[0]), r.get("timestamp_created"), sorted((r.get("author") or {}).keys()))
        in_range = all(lo <= x.get("timestamp_created", 0) < hi for x in res[0])
        if not in_range:
            log.warning("new backend ignored the date range! falling back to old backend")
        else:
            return "new"
    else:
        log.warning("new backend returned nothing; trying old backend")
    res = fetch_page_old(client, appid, "*", 5)
    if res is not None and res[0]:
        log.info("old backend OK")
        return "old"
    raise RuntimeError("Neither review backend works — check network / rate limit.")
