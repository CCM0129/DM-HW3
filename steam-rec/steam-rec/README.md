# 以內容知識圖譜做 Steam 遊戲推薦（陽明交大 資料探勘 HW3）

**任務**：輸入一位 Steam 使用者過去的評論（喜歡 / 不喜歡哪些遊戲），從 50 個候選遊戲中排出前 10 名，每款附一句推薦理由。50 個候選是 1 個隱藏答案加上 49 個抽樣的負例。

**研究問題**：在相同候選之下，把 Steam 商店的 metadata 整理成結構化的知識圖譜（KG），能不能讓推薦更準？特別是**沒有任何互動的新遊戲**（冷啟動）。KG 能不能讓推薦**理由**更有根據、更個人化？

**主方法 Ours-H**：
1. LightGBM LambdaRank 合併兩類特徵：
   - KG 內容特徵：候選遊戲和使用者喜歡的遊戲共有的開發商、系列、類型、tag 等，依 IDF 加權。
   - 協同過濾（CF）特徵：co-like cosine、ItemKNN、EASE、BPR。
2. 沒有互動的新遊戲，改用 KG 內容分數決定它在排序中的位置。
3. LLM（Qwen3-8B-FP8，temperature 0）依「連到使用者歷史的 KG 路徑」為每款推薦遊戲寫一句理由。

寫論文和簡報用的交接文件：[`docs/HANDOFF.md`](docs/HANDOFF.md)。

## 主要結果（測試集，只跑一次）

- **測試集**：2,000 位使用者，2026 上半年。
- **冷啟動題組**：另外 2,000 位使用者，答案是 history 期間之後才上市的遊戲。
- **評估方式**：主評估是抽樣的 1+49 候選。全遊戲排序（約 1,400 款）是穩健性檢查。

| 方法 | HR@10 | NDCG@10 | 冷啟動 HR@10 | 全遊戲排序 HR@20 |
|---|---|---|---|---|
| B1 MostPop | 0.133 | 0.055 | 0.000 | 0.005 |
| B2 BPR-MF | 0.503 | 0.282 | 0.000 | 0.104 |
| B2b ItemKNN | 0.502 | 0.281 | 0.003 | 0.110 |
| B2c EASE | 0.511 | 0.290 | 0.000 | 0.116 |
| B5 KG-overlap（不學習） | 0.400 | 0.217 | 0.348 | 0.071 |
| B3 LLM 重排，只給名稱 | 0.392 | 0.202 | 0.294 | — |
| B4 LLM 重排，metadata 文字 | 0.424 | 0.219 | **0.473** | — |
| LLM 重排，KG 路徑 | 0.367 | 0.180 | 0.389 | — |
| KG scorer（Ours-H 的冷啟動 fallback） | 0.501 | 0.286 | 0.406 | 0.113 |
| **Ours-H** | **0.558** | **0.323** | 0.406 | **0.126** |
| Ours-H 拿掉 KG 特徵 | 0.543 | 0.308 | 0.406 | 0.118 |

**Ours-H 和 baselines 的比較**（NDCG@10 差距，括號內是配對 bootstrap 95% 信賴區間）：

| 比較對象 | 抽樣評估 | 全遊戲排序 |
|---|---|---|
| BPR | +0.040 [0.028, 0.052] | 仍然贏 |
| EASE | +0.033 [0.024, 0.042] | **打平**：+0.003 [−0.000, 0.006] |
| Ours-H 拿掉 KG 特徵 | +0.015 [0.008, 0.022] | — |

**冷啟動**：所有 CF 方法在新遊戲上都是 0。有了 KG 的內容資訊，新遊戲才推得出來。

**推薦理由的人工檢查**：抽 50 個推薦，每個有 3 個理由，盲測標記。

| LLM 輸入 | 有根據 | 個人化 |
|---|---|---|
| KG 路徑 | 0.72 | 1.00 |
| metadata 文字 | 0.12 | 0.40 |
| 只給名稱 | 0.34 | 0.64 |

自動 grounding 檢查和 LLM judge 對三種輸入的排序都一樣。

完整表格（含信賴區間、slice、coverage、成本）在 [`results/`](results/)，各檔內容見[結果檔案](#結果檔案)。

## 目錄結構

```
configs/            crawl.yaml（時間範圍、上限、請求間隔）、eval.yaml（切分、seed、各項設定）
src/crawl/          Steam 評論 / appdetails / SteamSpy 爬蟲（依序發送、限速、可續跑）
src/data/           清理規則
src/eval/           出題、指標（HR、NDCG、MRR、bootstrap 信賴區間）
src/kg/             KG schema、Wikidata SPARQL
src/rec/            KG 索引、KG scorer、baselines（MostPop、BPR-MF、EASE）、Ours-H 特徵、
                    LLM prompt / 重排 / 推薦理由
src/analysis/       pilot 統計、理由 grounding
scripts/            每個 pipeline 步驟一個進入點（見下方）
data/processed/kg/  KG（三元組、遊戲名稱、co_liked_with 邊、scorer 權重），不含使用者資料
data/release/       公開資料集（使用者 id 已加鹽 hash）
results/            產生的報表（data/processed/report/ 的複本）
annotations/        推薦理由的盲測人工檢查（標記表、對照表、標記、分數）
docs/               作業規格、交接文件
```

程式碼、註解、設定檔與產生的報表都是英文，因為論文用英文撰寫，報表裡的數字和名稱可以直接引用。

## 安裝

```bash
# 只跑爬蟲（Python ≥ 3.10）
pip install -r requirements.txt
cp .env.example .env          # STEAM_API_KEY 可不填；.env 絕對不要 commit

# 其他所有步驟（Python 3.12；只有 LLM 步驟需要 CUDA GPU）
conda create -n steamrec python=3.12 && conda activate steamrec
pip install -r requirements-llm.txt      # vLLM（會一併安裝 torch）、LightGBM、scikit-learn、openpyxl
hf download Qwen/Qwen3-8B-FP8
```

注意事項：
- 所有指令都在這個目錄（`steam-rec/steam-rec/`）下執行。
- 所有隨機步驟都固定 seed（`configs/eval.yaml`）。
- 爬蟲和長時間的工作中斷後，重新執行同一個指令就會接著跑。

## Pipeline

| 步驟 | 指令 | 輸出 |
|---|---|---|
| 1. 爬取 metadata 與評論（約 12 小時、5.1 萬次請求） | `python -m scripts.crawl_full` | `data/raw/` |
| | `python -m scripts.crawl_tags` | SteamSpy tags |
| | `python -m scripts.crawl_counts`（`--eval-periods` 只用於評估權重） | 每季真實評論數 |
| 2. 清理 | `python -m scripts.clean` | `data/processed/interactions.csv.gz`、`games.csv` |
| 3. 出題 | `python -m scripts.crawl_coldstart`，再 `python -m scripts.build_questions` | `data/processed/questions/*.jsonl` |
| 4. 建 KG | `python -m scripts.build_kg` | `data/processed/kg/` |
| 5. KG scorer | `python -m scripts.train_kg_scorer` | co_liked 邊與權重 |
| 6. Baselines | `python -m scripts.run_baselines`；`python -m scripts.run_kg_overlap --set <set>` | `data/processed/runs/` |
| 7. Ours-H 與 EASE | `python -m scripts.train_hybrid`（在 valid 上選設定），再加 `--write-runs` | runs 與 `data/processed/hybrid/` |
| 8. LLM 重排（GPU） | `python -m scripts.run_llm --set test --runs names kga:3 texta:3` | runs |
| 9. 推薦理由（GPU） | `python -m scripts.run_explain --set test`；`python -m scripts.eval_explain --set test` | `data/processed/explain/` |
| 10. 報表 | `report`、`eval_full_catalogue`、`cases`、`tag_sensitivity`、`build_cost`、`prompt_example`（各用 `python -m scripts.<名稱>`） | `data/processed/report/` |
| 11. 人工檢查 | `make_manual_sheet` → 標記 `annotations/manual_check.xlsx` → `score_manual` | `annotations/` |
| 12. 公開資料集 | `python -m scripts.release_data`（salt 存在 `.env` 的 `DATA_SALT`） | `data/release/` |

`--set` 可以是 `valid`、`test` 或 `coldstart`（`run_kg_overlap` 另外接受 `coldstart_valid`）。所有設計選擇都只在驗證集上決定，測試集只跑一次（例外見[揭露事項](#揭露事項)）。

## 資料

| 項目 | 內容 |
|---|---|
| 來源 | Steam `IUserReviewsService/GetAppReviews`（有時間戳的評論）、商店 `appdetails`、SteamSpy tags、Wikidata |
| 期間 | 2023-01-01 到 2026-06-30（UTC） |
| 切分 | history < 2025-07-01，valid 2025 下半年，test 2026 上半年 |
| 遊戲 | 1,411 款（SteamSpy 評論數 ≥ 200） |
| 清理後評論 | 3,372,049 則，來自 2,587,954 位使用者；好評率 86.9% |
| 正例 | `voted_up` = 喜歡；不喜歡的遊戲留在歷史中當負面訊號 |
| KG | 30,101 條三元組、2,775 個實體、10 種內容關係，另加 `co_liked_with` |
| 冷啟動遊戲 | Hollow Knight: Silksong、Mewgenics、Final Fantasy Tactics: The Ivalice Chronicles（history 期間 0 則評論） |

**公開資料集**在 [`data/release/`](data/release/)，約 124 MB。檔案清單、欄位和還原方式見它的 [README](data/release/README.md)。

- **內容**：互動資料、所有測試題、每個方法的排名、所有 LLM 推薦理由，以及建 KG 用的遊戲 metadata。
- **隱私處理**：
  - 每個 Steam 使用者 id 都換成加鹽的 SHA-256 hash，salt 保密。
  - Steam 評論 id 重新編號，保留原本順序。
  - 不公開評論內文。
  - 原始爬取資料（含評論內文和真實 id）不公開。
- **可重現性**：hash 後列的順序不變，用公開資料重建的 CF 模型和原本完全相同（已用 `co_liked_with` 邊驗證）。

## 結果檔案

| 檔案 | 內容 |
|---|---|
| `results/tables.md` | 各題組的主表：HR@10 / NDCG@10 / MRR（含信賴區間）、與 Ours-H 的差距、熱門度加權指標、slice（歷史長度、長尾、新上市）、coverage、冷啟動分遊戲結果、LLM 成本 |
| `results/full_catalogue.md` | 全遊戲排序 |
| `results/tag_sensitivity.md` | 拿掉所有 SteamSpy tag 邊後的全部結果 |
| `results/cases.md` | 案例 C1–C4（KG 幫上忙 / 害到 / 冷啟動 / 輸給 LLM），以及全部測試題的錯誤模式 |
| `results/build_cost.md` | 每個元件的建置與推論時間、token 數 |
| `results/examples.md` | 一款遊戲處理後的樣子、一列 Ours-H 特徵、一份完整的推薦理由 prompt 與輸出 |
| `data/processed/kg/example.md`、`kg_stats.json` | KG 範例與各關係的覆蓋率 |
| `annotations/manual_check_results.json` | 人工檢查分數 |

`results/` 是 `data/processed/report/` 的複本。重新產生報表後，要再複製一次。

## 揭露事項

1. **Cold placement。**
   - KG scorer 的冷啟動放置法，是第一次跑 test 之後才加上的。
   - 那次 test 顯示，冷啟動遊戲的分數尺度不對，全部被排在最後。
   - 修正方法沒有參數，並在新建的 `coldstart_valid` 題組上驗證。
   - 修正前的版本列為 `kgscore_nocold`。
2. **Ours-H 修正。**
   - 驗證集原本選到「加入熱門度、發售天數特徵，冷啟動用原始分數」的版本。
   - 驗證集上的兩項檢查顯示它在利用抽樣評估的漏洞：
     - 熱門度加權 HR@10：0.442 對 0.565；
     - 全遊戲排序冷啟動 HR@20：0.044 對 0.096。
   - 換掉它的時候，它的 test 已經跑過了。被換掉的版本列為 `hybrid_ctx`。
3. **Tag 是現在的快照。**
   - SteamSpy tag 含有 valid 和 test 期間的投票。
   - `results/tag_sensitivity.md` 拿掉全部 tag 之後：
     - Ours-H 仍贏 BPR（+0.030）和 EASE（+0.022）；
     - KG 特徵相對「Ours-H 拿掉 KG」的增量降到 +0.004 [−0.001, 0.010]，不顯著。
4. **遊戲池挑選。**
   - 遊戲池依 SteamSpy 的累計評論數挑選。
   - 熱門度特徵和 MostPop 只用 history 期間的評論數。
