"""Record chat-given manual labels into annotations/manual_check.xlsx (+ manual_labels.jsonl backup).

    python -m scripts.record_label 1 "A 11 B 10 C 00" ["note"]
    python -m scripts.record_label --show 1          # print one item (blind: no system names)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from openpyxl import load_workbook

from scripts.make_manual_sheet import SHEET

ANN = Path(__file__).resolve().parents[1] / "annotations"
XLSX, LOG = ANN / "manual_check.xlsx", ANN / "manual_labels.jsonl"


def rows_of(ws, item: int) -> dict[str, int]:
    out = {}
    cur = None
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value is not None:
            cur = int(ws.cell(r, 1).value)
        if cur == item:
            out[ws.cell(r, 8).value] = r
    return out


def main() -> None:
    wb = load_workbook(XLSX)
    ws = wb[SHEET]
    if sys.argv[1] == "--show":
        item = int(sys.argv[2])
        rows = rows_of(ws, item)
        r0 = rows["A"]
        heads = [ws.cell(1, j).value for j in range(1, 8)]
        for j in range(2, 8):
            print(f"【{heads[j - 1]}】\n{ws.cell(r0, j).value}\n")
        for s in "ABC":
            print(f"{s}: {ws.cell(rows[s], 9).value}")
        return
    item, spec = int(sys.argv[1]), sys.argv[2]
    note = sys.argv[3] if len(sys.argv) > 3 else ""
    labs = dict((s, v) for s, v in re.findall(r"([ABC])\s*[:=]?\s*([01]{2})", spec.upper()))
    if set(labs) != set("ABC"):
        raise SystemExit(f"could not parse labels for A, B and C from: {spec!r}")
    rows = rows_of(ws, item)
    for s, v in labs.items():
        ws.cell(rows[s], 10, int(v[0]))
        ws.cell(rows[s], 11, int(v[1]))
    if note:
        ws.cell(rows["A"], 12, note)
    wb.save(XLSX)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"item": item, "labels": labs, "note": note}, ensure_ascii=False) + "\n")
    print(f"item {item} saved: {labs}")


if __name__ == "__main__":
    main()
