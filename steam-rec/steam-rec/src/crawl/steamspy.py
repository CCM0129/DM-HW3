"""SteamSpy: candidate game list (sorted by owners) and per-game tags.

API docs: https://steamspy.com/api.php
  - request=all&page=N : 1,000 apps per page, sorted by owners; 1 request / 60 s
  - request=appdetails&appid=X : includes user tags with votes; 1 request / s
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from .client import PoliteClient

log = logging.getLogger(__name__)
API = "https://steamspy.com/api.php"


def fetch_all_pages(n_pages: int, out_path: Path, interval: float = 61) -> list[dict]:
    """Fetch the first `n_pages` pages of request=all, cached to `out_path`.

    Returns apps in SteamSpy's order (by owners, descending).
    The docs are ambiguous whether pages start at 0 or 1, so we fetch from 0 and dedupe.
    """
    if out_path.exists():
        log.info("using cached %s", out_path)
        return json.loads(out_path.read_text(encoding="utf-8"))

    client = PoliteClient(min_interval=interval)
    apps: dict[int, dict] = {}
    order: list[int] = []
    for page in range(n_pages + 1):            # +1 to cover the 0/1-based ambiguity
        log.info("SteamSpy all page=%d (waiting %.0fs between pages)", page, interval)
        data = client.get_json(API, {"request": "all", "page": page}) or {}
        for k, v in data.items():
            appid = int(k)
            if appid not in apps:
                apps[appid] = v
                order.append(appid)
    result = [apps[a] for a in order]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    log.info("saved %d apps -> %s", len(result), out_path)
    return result
