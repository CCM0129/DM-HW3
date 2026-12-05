"""Stage 7: blinded manual check of explanation faithfulness (50 recommendations x 3 reasons).

    python -m scripts.make_manual_sheet     -> annotations/manual_check.xlsx + manual_check_key.json
    python -m scripts.score_manual          (after labelling)

Sample: 40 test + 10 coldstart users among the explained questions (first 500 of each set,
Ours-H top-10), one recommendation per user at a uniformly random rank 1-10 (seeded).
The three reasons (KG paths / metadata text / names only) are shown as A/B/C in a random
order per item; the mapping is in the key file, which the annotator should not open.
Labels per reason (2026-12-05, aligned with the spec's "supported by the input data"):
supported = every factual claim is backed by the data columns of the sheet (the game's KG
facts, the user's history, shared facts, co-liked games), NOT by outside knowledge; personal =
it ties the game to something specific in this user's history, and that tie is in the data.
The sheet UI is in Traditional Chinese for the annotator; game names, KG values and the
reasons stay in English (the reasons are the object being judged and must match the data).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from scripts.run_explain import load_scorer
from src.rec.kg_index import REL_NAME

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data/processed"
OUT = ROOT / "annotations"
VARIANTS = ["kg", "text", "names"]
PLAN = [("test", 40), ("coldstart", 10)]
SEED = 42
SHEET = "標記"
COL_SUPPORTED, COL_PERSONAL = "有根據 (1/0)", "個人化 (1/0)"
HEAD = ["題號", "使用者喜歡的遊戲", "使用者不喜歡的遊戲", "推薦的遊戲",
        "推薦遊戲的全部特徵（KG：Steam 標籤、類型、開發商、發行商、Wikidata）",
        "推薦遊戲與使用者遊戲共有的特徵",
        "共同喜好資料（co-liked）",
        "理由", "理由內容（英文，待評估的對象）", COL_SUPPORTED, COL_PERSONAL, "備註（選填）"]
REL_ZH = {"developed_by": "開發商", "published_by": "發行商", "has_genre": "類型（Steam）",
          "has_mode": "模式", "has_tag": "標籤", "in_series": "系列", "in_franchise": "系列作品群",
          "has_fine_genre": "細分類型（Wikidata）", "composed_by": "作曲", "created_by": "製作人"}
assert set(REL_ZH) == set(REL_NAME)


def facts_zh(appid: int, kg) -> str:
    by_rel: dict[str, list[str]] = {}
    for _, rel, lab in kg.ranked_facts(appid):
        by_rel.setdefault(rel, []).append(lab)
    return "\n".join(f"{REL_ZH[r]}：{', '.join(by_rel[r])}" for r in REL_NAME if r in by_rel) or "（無）"


def sample() -> tuple[list[dict], dict]:
    sc = load_scorer()
    kg = sc.kg
    rng = np.random.default_rng([SEED, 7])
    items, key = [], {}
    for s, n in PLAN:
        qs = {q["qid"]: q for q in map(json.loads, (PROC / "questions" / f"{s}.jsonl").open())}
        ex = {v: {r["qid"]: r for r in map(json.loads, (PROC / "explain" / f"{s}_{v}.jsonl").open())} for v in VARIANTS}
        ok = [qid for qid in ex["kg"] if all(all(ex[v][qid]["reasons"]) for v in VARIANTS)]
        for qid in rng.choice(sorted(ok), n, replace=False):
            q = qs[qid]
            k = int(rng.integers(0, 10))
            a = ex["kg"][qid]["recs"][k]
            perm = [VARIANTS[i] for i in rng.permutation(3)]
            item = len(items) + 1
            liked = [h["appid"] for h in q["history"] if h["liked"]]
            co = [kg.name(h) for h in liked if h in sc.co.get(a, {})]
            top_co = [kg.name(b) for b, _ in sorted(sc.co.get(a, {}).items(), key=lambda x: -x[1])[:5]]
            af = kg.facts.get(a, {})
            shared = []
            for h in q["history"]:
                common = sorted(af[e][1] for e in af.keys() & kg.facts.get(h["appid"], {}).keys())
                if common:
                    shared.append(f"{kg.name(h['appid'])}（{'喜歡' if h['liked'] else '不喜歡'}）：{', '.join(common)}")
            items.append({"item": item, "liked": "\n".join(kg.name(h) for h in liked) or "（無）",
                          "disliked": "\n".join(kg.name(h["appid"]) for h in q["history"] if not h["liked"]) or "（無）",
                          "game": kg.name(a), "facts": facts_zh(a, kg),
                          "shared": "\n".join(shared) or "（無）",
                          "co": f"使用者喜歡、且和這款常被一起喜歡的遊戲：{'; '.join(co) or '（無）'}\n\n"
                                f"和這款最常被一起喜歡的前 5 款：{'; '.join(top_co) or '（無：沒有共同喜好資料）'}",
                          "reasons": [ex[v][qid]["reasons"][k] for v in perm]})
            key[str(item)] = {"set": s, "qid": str(qid), "appid": int(a), "rank": k + 1, "slots": dict(zip("ABC", perm))}
    return items, key


def write_xlsx(items: list[dict], path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    F, FB = Font(name="Arial", size=11), Font(name="Arial", size=11, bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")
    yellow = PatternFill("solid", fgColor="FFFF00")
    grey = PatternFill("solid", fgColor="D9D9D9")
    thick = Side(style="medium")
    wb = Workbook()

    ins = wb.active
    ins.title = "說明"
    lines = [
        ("推薦理由人工檢查（50 題 × 3 個理由 = 150 個理由）", FB),
        ("", F),
        ("要填什麼：只填「標記」工作表的黃色格子（J、K 欄必填，L 欄備註選填），其他格子不要改。", F),
        ("每一題是推薦給某位 Steam 使用者的一款遊戲。A、B、C 三個理由由不同系統寫成，每題順序隨機。"
         "請每個理由獨立判斷，不要猜是哪個系統寫的。", F),
        ("只根據 B–G 欄的資料判斷，不要用你自己對遊戲的了解，也不要查商店頁："
         "現實中正確、但資料裡找不到的內容，一律算「沒根據」。", F),
        ("", F),
        ("【有根據】填 1：理由裡「每一句事實」都能在 B–G 欄找到根據。只要有一句找不到或和資料矛盾，就填 0。", FB),
        ("・遊戲的類型、標籤、開發商、系列、玩法 → E 欄要有對應的特徵。同義改寫可以，例如 "
         "turn-based tactics = Turn-Based Tactics、challenging = Difficult、open-world = Open World。", F),
        ("・「你喜歡 / 玩過 Y」 → Y 要在 B 欄（或 C 欄，如果說的是不喜歡）。", F),
        ("・「和 Y 一樣有 X」「shared with Y」 → F 欄裡 Y 那一行要有 X。", F),
        ("・「喜歡 Y 的玩家也喜歡它」「liked together with Y」 → Y 要出現在 G 欄。", F),
        ("・純主觀評價（fun、engaging、you may enjoy、great experience）不算事實，忽略。", F),
        ("", F),
        ("【個人化】填 1：理由確實連到「這位使用者」的歷史（點名 B / C 欄的遊戲，或指出和它們共有的特徵），"
         "而且這個連結在 F 欄或 G 欄找得到。泛泛而談、沒連到使用者，或連結是錯的 → 0。", FB),
        ("", F),
        ("備註：選填，例如寫下哪一句沒根據。大約 1 小時，可以分段做，存檔後下次接著標。", F),
        ("請不要打開 manual_check_key.json（A/B/C 的對照表），否則就不是盲測了。", F),
        ("", F),
        ("範例（虛構，不在 50 題內）。推薦遊戲：Hades。E 欄：標籤 Rogue-lite, Action, Greek Mythology；"
         "開發商 Supergiant Games。使用者喜歡 Dead Cells。F 欄：Dead Cells（喜歡）：Rogue-lite, Action。", FB),
    ]
    for r, (t, f) in enumerate(lines, 1):
        ins.cell(r, 1, t).font = f
        ins.cell(r, 1).alignment = wrap
    ex_row = len(lines) + 1
    example = [["理由", "有根據", "個人化", "說明"],
               ["A rogue-lite action game like Dead Cells, which you liked.", 1, 1, "Rogue-lite、Action 都在 F 欄 Dead Cells 那一行"],
               ["Fast rogue-lite combat set in Greek mythology; a fun pick.", 1, 0, "特徵都在 E 欄，但沒連到使用者"],
               ["From the makers of Dead Cells, with a great soundtrack.", 0, 0, "開發商不同；資料沒有配樂相關特徵"],
               ["Like Dead Cells, it has deep crafting and base building.", 0, 0, "資料裡沒有 crafting、base building"]]
    for i, row in enumerate(example):
        for j, v in enumerate(row):
            c = ins.cell(ex_row + i, j + 1, v)
            c.font = FB if i == 0 else F
            c.alignment = wrap
    for col, w in zip("ABCD", (110, 9, 9, 45)):
        ins.column_dimensions[col].width = w

    ws = wb.create_sheet(SHEET)
    for j, h in enumerate(HEAD, 1):
        c = ws.cell(1, j, h)
        c.font, c.alignment, c.fill = FB, wrap, grey
    dv = DataValidation(type="list", formula1='"0,1"', allow_blank=True, errorTitle="只能填 0 或 1",
                        error="請填 1（是）或 0（否）。")
    ws.add_data_validation(dv)
    r = 2
    for it in items:
        for s, reason in zip("ABC", it["reasons"]):
            vals = ([it["item"], it["liked"], it["disliked"], it["game"], it["facts"], it["shared"], it["co"]]
                    if s == "A" else [it["item"], "", "", "", "", "", ""]) + [s, reason, None, None, None]
            for j, v in enumerate(vals, 1):
                c = ws.cell(r, j, v)
                c.font, c.alignment = F, wrap
                if j >= 10:
                    c.fill = yellow
                if s == "C":
                    c.border = Border(bottom=thick)
            dv.add(f"J{r}:K{r}")
            r += 1
    for col, w in zip("ABCDEFGHIJKL", [6, 26, 22, 20, 48, 40, 34, 6, 50, 10, 10, 25]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "H2"
    last = r - 1

    sm = wb.create_sheet("進度")
    rows = [("每欄應標數量", len(items) * 3),
            ("「有根據」已標", f"=COUNT({SHEET}!J2:J{last})"),
            ("「個人化」已標", f"=COUNT({SHEET}!K2:K{last})"),
            ("全部完成", '=IF(AND(B2=B1,B3=B1),"是","否")')]
    for i, (a, b) in enumerate(rows, 1):
        sm.cell(i, 1, a).font = F
        sm.cell(i, 2, b).font = F
    sm.cell(6, 1, "各系統的比例在標記完成後由 scripts/score_manual.py 計算（A/B/C 對照表在 manual_check_key.json）。").font = F
    sm.column_dimensions["A"].width = 40
    wb.save(path)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    items, key = sample()
    path = OUT / "manual_check.xlsx"
    if path.exists():
        raise SystemExit(f"{path} exists (may hold labels); move it away first")
    write_xlsx(items, path)
    (OUT / "manual_check_key.json").write_text(json.dumps(key, indent=1))
    print(f"wrote {path} ({len(items)} items)")


if __name__ == "__main__":
    main()
