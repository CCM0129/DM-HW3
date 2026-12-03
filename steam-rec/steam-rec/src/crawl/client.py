"""Polite HTTP client: fixed minimum interval between requests + exponential backoff.

Steam's store / review endpoints return 429 (and sometimes 403) when you go too fast.
We never parallelize; one request at a time, spaced by `min_interval` seconds.
"""
from __future__ import annotations

import logging
import random
import time

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {403, 429, 500, 502, 503, 504}


class PoliteClient:
    def __init__(self, min_interval: float = 1.0, max_retries: int = 8,
                 timeout: float = 30.0, session: requests.Session | None = None):
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.setdefault(
            "User-Agent", "NYCU-DataMining-HW3-research-crawler (academic, low-rate)")
        self._last = 0.0
        self.stats = {"requests": 0, "ok": 0, "throttled": 0, "errors": 0}

    def _wait_turn(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get_json(self, url: str, params: dict | None = None) -> dict | None:
        """Return parsed JSON, or None for a non-retryable failure (e.g. 400/404)."""
        backoff = 10.0
        for attempt in range(1, self.max_retries + 1):
            self._wait_turn()
            self.stats["requests"] += 1
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                self.stats["errors"] += 1
                log.warning("network error (%s), attempt %d, sleeping %.0fs", e, attempt, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 600)
                continue

            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    self.stats["errors"] += 1
                    log.warning("non-JSON 200 from %s, attempt %d", url, attempt)
                    time.sleep(backoff)
                    backoff = min(backoff * 2, 600)
                    continue
                self.stats["ok"] += 1
                return data

            if r.status_code in RETRY_STATUS:
                self.stats["throttled"] += 1
                ra = r.headers.get("Retry-After", "")
                sleep = float(ra) if ra.isdigit() else backoff
                log.warning("HTTP %d, attempt %d, sleeping %.0fs", r.status_code, attempt, sleep)
                time.sleep(sleep + random.uniform(0, 2))
                backoff = min(backoff * 2, 600)
                continue

            log.error("HTTP %d for %s params=%s — giving up on this request",
                      r.status_code, url, params)
            self.stats["errors"] += 1
            return None

        raise RuntimeError(f"Too many retries for {url}")
