"""Wikidata facts for pool games, joined on the Steam application ID (P1733).

Properties (decided 2026-12-04):
  P179 part of the series      -> in_series
  P136 genre (fine-grained)    -> has_fine_genre
  P8345 media franchise        -> in_franchise
  P1434 takes place in fictional universe -> in_franchise
  P86 composer                 -> composed_by
  P57 director, P287 designer  -> created_by   (key creators)

Wikidata is a current snapshot; these facts are static production metadata, so the
leakage risk is negligible (noted in the paper).
"""
from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)
ENDPOINT = "https://query.wikidata.org/sparql"
UA = "academic-course-project/0.1 (steam-rec; low-rate)"
PROPS = ["P179", "P136", "P8345", "P1434", "P86", "P57", "P287"]


def _query(sparql: str) -> list[dict]:
    req = urllib.request.Request(
        ENDPOINT, data=urllib.parse.urlencode({"query": sparql}).encode(),
        headers={"Accept": "application/sparql-results+json", "User-Agent": UA,
                 "Content-Type": "application/x-www-form-urlencoded"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)["results"]["bindings"]
        except Exception as e:  # noqa: BLE001 - retry on any transport / parse error
            log.warning("wikidata attempt %d failed: %s", attempt + 1, e)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("wikidata query failed")


def fetch_wikidata(appids: list[int], out_path: Path) -> list[dict]:
    """Rows: {appid, pid, qid, label}. Cached in `out_path`."""
    if out_path.exists():
        return json.loads(out_path.read_text(encoding="utf-8"))
    values = " ".join(f'"{a}"' for a in sorted(appids))
    rows = []
    for pid in PROPS:
        q = (f'SELECT ?steam ?v ?vLabel WHERE {{ VALUES ?steam {{ {values} }} '
             f'?g wdt:P1733 ?steam ; wdt:{pid} ?v . '
             f'SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }} }}')
        res = _query(q)
        for b in res:
            qid = b["v"]["value"].rsplit("/", 1)[-1]
            label = b.get("vLabel", {}).get("value", qid)
            rows.append({"appid": int(b["steam"]["value"]), "pid": pid, "qid": qid, "label": label})
        log.info("wikidata %s: %d rows", pid, len(res))
        time.sleep(2)
    out_path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows
