"""Stage 7: score the blinded manual check (annotations/manual_check.xlsx, filled by a person).

    python -m scripts.score_manual   -> annotations/manual_check_results.json (+ printed table)

Per system (kg / text / names): share of reasons labelled supported and personal, with 95%
bootstrap CIs over items, and paired differences KG - text and KG - names (same items).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.make_manual_sheet import COL_PERSONAL, COL_SUPPORTED, SHEET

ROOT = Path(__file__).resolve().parents[1]
ANN = ROOT / "annotations"
VARIANTS = ["kg", "text", "names"]


def main() -> None:
    key = json.loads((ANN / "manual_check_key.json").read_text())
    L = pd.read_excel(ANN / "manual_check.xlsx", sheet_name=SHEET)
    L["題號"] = L["題號"].ffill().astype(int)
    lab = {}
    missing = 0
    for _, r in L.iterrows():
        v = key[str(r["題號"])]["slots"][r["理由"]]
        c, p = r[COL_SUPPORTED], r[COL_PERSONAL]
        if pd.isna(c) or pd.isna(p):
            missing += 1
            continue
        lab[(r["題號"], v)] = (int(c), int(p))
    items = sorted({i for i, _ in lab if all((i, v) in lab for v in VARIANTS)})
    if missing:
        print(f"WARNING: {missing} reasons unlabelled; scoring {len(items)} fully labelled items")
    idx = np.random.default_rng(0).integers(0, len(items), (2000, len(items)))
    A = {v: np.array([lab[(i, v)] for i in items], dtype=float) for v in VARIANTS}

    def ci(x):
        b = x[idx].mean(1)
        return [round(float(x.mean()), 3), round(float(np.percentile(b, 2.5)), 3), round(float(np.percentile(b, 97.5)), 3)]
    res = {"n_items": len(items), "unlabelled_reasons": missing}
    for j, m in enumerate(["supported", "personal"]):
        res[m] = {v: ci(A[v][:, j]) for v in VARIANTS}
        res[m]["kg_minus_text"] = ci(A["kg"][:, j] - A["text"][:, j])
        res[m]["kg_minus_names"] = ci(A["kg"][:, j] - A["names"][:, j])
        res[m]["both_supported_and_personal"] = {v: ci(A[v][:, 0] * A[v][:, 1]) for v in VARIANTS} if m == "personal" else None
    (ANN / "manual_check_results.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
