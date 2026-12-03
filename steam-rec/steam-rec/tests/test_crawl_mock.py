import json, random, sys, time, shutil, tempfile
from pathlib import Path
from urllib.parse import urlparse
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logging
logging.disable(logging.WARNING)
import src.crawl.client as cl
cl.time.sleep = lambda s: None  # speed up

from src.crawl.reviews import ReviewCrawler, quarter_windows, to_ts, probe_backend
from src.crawl.client import PoliteClient
from src.analysis.pilot_stats import load_reviews, compute, to_markdown

TMP = Path(tempfile.gettempdir()) / "steamrec_test"
rng = random.Random(0)
START, END = to_ts("2023-01-01"), to_ts("2026-07-01")
USERS = [str(76561198000000000 + i) for i in range(300)]
DB = {}
for app in [10, 20, 30]:
    revs = []
    for k in range(rng.randint(500, 1500)):
        revs.append({"recommendationid": f"{app}-{k}", "language": "english", "review": "ok",
                     "timestamp_created": rng.randint(START - 86400*200, END + 86400*30),
                     "voted_up": rng.random() < 0.8, "received_for_free": False, "refunded": False,
                     "author": {"steamid": int(rng.choice(USERS)), "num_reviews": 5, "playtime_at_review": 300}})
    revs.sort(key=lambda r: -r["timestamp_created"])
    DB[app] = revs

class Resp:
    def __init__(self, code, data): self.status_code=code; self._d=data; self.headers={}
    def json(self): return self._d

class FakeSession:
    def __init__(self, mode="new", throttle_every=0):
        self.headers={}; self.mode=mode; self.n=0; self.throttle_every=throttle_every
    def get(self, url, params=None, timeout=None):
        self.n += 1
        if self.throttle_every and self.n % self.throttle_every == 0:
            return Resp(429, None)
        if "IUserReviewsService" in url:
            if self.mode != "new": return Resp(404, None)
            p = json.loads(params["input_json"])
            revs = [r for r in DB.get(p["appid"], []) if p["date_range_start"] <= r["timestamp_created"] <= p["date_range_end"]]
            off = 0 if p["cursor"] == "*" else int(p["cursor"])
            page = revs[off:off+p["num_per_page"]]
            nxt = str(off+len(page)) if page else p["cursor"]
            return Resp(200, {"response": {"reviews": page, "cursor": nxt}})
        if "appreviews" in url:
            app = int(urlparse(url).path.split("/")[-1])
            off = 0 if params["cursor"] == "*" else int(params["cursor"])
            page = DB[app][off:off+params["num_per_page"]]
            return Resp(200, {"success": 1, "reviews": page, "cursor": str(off+len(page)) if page else params["cursor"]})
        return Resp(404, None)

W = quarter_windows("2023-01-01", "2026-07-01")
assert len(W) == 14 and W[0][0] == "2023Q1" and W[-1][0] == "2026Q2", W
split = {"history_end": "2025-07-01", "valid_end": "2026-01-01"}

def run(mode, cap, outname, throttle=0, interrupt_after=None):
    out = TMP/outname
    c = PoliteClient(min_interval=0, session=FakeSession(mode, throttle))
    backend = probe_backend(c, appid=10)
    cr = ReviewCrawler(c, out, W, cap, 100, "all", backend)
    for i, a in enumerate([10, 20, 30]):
        if interrupt_after is not None and i == interrupt_after: break
        cr.crawl_app(a)
    return out, backend, c

for mode in ["new", "old"]:
    shutil.rmtree(TMP/f"t_{mode}", ignore_errors=True)
    out, backend, c = run(mode, 40, f"t_{mode}", throttle=7)
    assert backend == mode, (backend, mode)
    df = load_reviews(out)
    # every review inside global window, per (app, quarter) <= cap
    assert df.timestamp_created.between(START, END-1).all()
    df["q"] = df.timestamp_created.apply(lambda t: next(l for l, lo, hi in W if lo <= t < hi))
    mx = df.groupby(["appid", "q"]).size().max()
    assert mx <= 40, mx
    # expected count per (app,q) = min(cap, available)
    for a in [10,20,30]:
        for l, lo, hi in W:
            avail = sum(lo <= r["timestamp_created"] < hi for r in DB[a])
            got = ((df.appid==a)&(df.q==l)).sum()
            assert got == min(40, avail), (mode, a, l, got, avail)
    print(mode, "OK", len(df), "rows; client", c.stats)

# resume test: interrupt after 1 app, rerun, compare with full
shutil.rmtree(TMP/"t_resume", ignore_errors=True)
run("new", 40, "t_resume", interrupt_after=1)
n1 = len(load_reviews(Path(TMP/"t_resume")))
out, _, c2 = run("new", 40, "t_resume")
df = load_reviews(out)
assert len(df) == len(load_reviews(TMP/"t_new")), (len(df),)
print("resume OK", n1, "->", len(df))
# rerun everything: no new requests besides probe
out, _, c3 = run("new", 40, "t_resume")
assert c3.stats["requests"] == 1, c3.stats
print("idempotent rerun OK")

s = compute(df, split, [3,5])
print(to_markdown(s))
print("ALL TESTS PASSED")
