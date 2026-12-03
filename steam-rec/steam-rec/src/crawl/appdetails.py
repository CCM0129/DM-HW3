"""Steam store appdetails: release date + metadata (for pool split now, KG in Stage 4).

Endpoint: https://store.steampowered.com/api/appdetails?appids=<id>&l=english&cc=us
Rate limit: ~200 requests / 5 min per IP -> keep >= 1.5 s between requests.
One app per request (multi-appid requests only work with filters=price_overview).

Output: data/raw/appdetails.jsonl, one line per app: {"appid", "success", "data"}.
Resumable: apps already in the file are skipped.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from pathlib import Path

from .client import PoliteClient

log = logging.getLogger(__name__)
URL = "https://store.steampowered.com/api/appdetails"


def load_appdetails(path: Path) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if path.exists():
        # iterate the file (splits on "\n" only); str.splitlines() would also split on
        # U+2028 / U+2029, which appear inside some store descriptions
        with path.open(encoding="utf-8") as f:
            lines = list(f)
        for line in lines:
            if line.strip():
                row = json.loads(line)
                out[int(row["appid"])] = row
    return out


def crawl_appdetails(client: PoliteClient, appids: list[int], path: Path) -> dict[int, dict]:
    done = load_appdetails(path)
    todo = [a for a in appids if a not in done]
    log.info("appdetails: %d cached, %d to fetch", len(done), len(todo))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for i, appid in enumerate(todo, 1):
            data = client.get_json(URL, {"appids": appid, "l": "english", "cc": "us"}) or {}
            entry = data.get(str(appid)) or {}
            row = {"appid": appid, "success": bool(entry.get("success")),
                   "data": entry.get("data") if entry.get("success") else None}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            done[appid] = row
            if i % 100 == 0 or i == len(todo):
                log.info("appdetails %d/%d | client stats %s", i, len(todo), client.stats)
    return done


_FORMATS = ["%d %b, %Y", "%b %d, %Y", "%d %B, %Y", "%B %d, %Y", "%b %Y", "%B %Y", "%Y"]


def parse_release_date(rd: dict | None) -> date | None:
    """Parse Steam's free-text release date (English locale). None if unknown/coming soon.

    Month-only or year-only dates map to the first day of that period.
    """
    if not rd or rd.get("coming_soon"):
        return None
    s = (rd.get("date") or "").strip()
    if not s:
        return None
    for fmt in _FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    m = re.fullmatch(r"Q([1-4]) (\d{4})", s)
    if m:
        return date(int(m.group(2)), 3 * (int(m.group(1)) - 1) + 1, 1)
    return None
