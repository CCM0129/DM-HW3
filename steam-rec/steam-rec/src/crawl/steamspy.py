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
    Pages are 0-based (verified 2026-12-03: page 0 starts with Dota 2 / CS / TF2,
    page 1 is a disjoint set of 1,000 apps). Each page is cached separately under
    `<out_path stem>_pages/` so a failure on a later page (SteamSpy sometimes answers
    "Connection failed: Too many connections") does not lose the earlier ones.
    """
    if out_path.exists():
        log.info("using cached %s", out_path)
        return json.loads(out_path.read_text(encoding="utf-8"))

    page_dir = out_path.parent / f"{out_path.stem}_pages"
    page_dir.mkdir(parents=True, exist_ok=True)
    client = PoliteClient(min_interval=interval)
    apps: dict[int, dict] = {}
    order: list[int] = []
    for page in range(n_pages):
        page_file = page_dir / f"page{page}.json"
        if page_file.exists():
            log.info("SteamSpy all page=%d (cached)", page)
            data = json.loads(page_file.read_text(encoding="utf-8"))
        else:
            log.info("SteamSpy all page=%d (waiting %.0fs between pages)", page, interval)
            data = client.get_json(API, {"request": "all", "page": page}) or {}
            if not data:
                raise RuntimeError(f"SteamSpy all page={page} returned no data")
            page_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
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
