# Steam 評論與遊戲知識資料集（陽明交大 資料探勘 HW3）

由 `python -m scripts.release_data` 產生。資料夾結構對應 `data/processed/` 和 `data/raw/`，複製回原位就能重跑 pipeline。

## 隱私處理

- **使用者 id。** 每個 Steam 使用者 id 都換成 `sha256(salt + steamid)` 的前 16 碼。
  - salt 是保密的，不在 repo 裡，所以無法拿已知的 steamid 去比對出某人的資料。
  - 同一位使用者在所有檔案中的 hash 都相同。
  - 2,961,876 位使用者之間沒有任何碰撞。
- **評論 id。** Steam 的評論 id（`recommendationid`）可以連到評論者的個人頁面，所以改成保留原本順序的 9 位數流水號。
- **不公開。** 評論內文。
- **殘餘風險。** Steam 評論本身是公開的。有心人仍可能拿（遊戲, 時間戳）去對照商店頁面，找出評論者。

## 檔案

| 檔案 | 筆數 | 內容 |
|---|---|---|
| `processed/interactions.csv.gz.part1-3` | 3,372,049 | 有上限爬取的清理後評論，2023-01 到 2026-06；用 `cat` 接回（見下方還原步驟） |
| `processed/interactions_coldstart.csv.gz` | 459,932 | 3 款冷啟動遊戲在 valid/test 期間的評論（不設上限），只用於冷啟動題組 |
| `processed/games.csv` | 1,411 | 遊戲池：appid、名稱、pool（A = 2025-07 前上市，B = 之後）、上市日、各期間爬到的評論數、冷啟動標記 |
| `processed/clean_stats.json` | | 清理統計 |
| `processed/questions/{valid,coldstart_valid,test,coldstart}.jsonl` | 500 / 500 / 2,000 / 2,000 | 所有方法共用的測試題 |
| `processed/hybrid/train_questions.jsonl.gz` | 23,699 | history 期間內的虛擬題，用來訓練 Ours-H |
| `processed/runs/<set>_<method>.jsonl.gz` | | 每個方法對每一題的排名；`.summary.json` 有指標與成本 |
| `processed/explain/<set>_<kg\|text\|names>.jsonl.gz` | 每檔 500 | Ours-H 前 10 名的 LLM 推薦理由，依輸入類型分檔；`*_eval.json` 有 grounding 與 judge 分數；`kgscore/` 是第一次的版本（KG scorer 的前 10 名） |
| `raw/appdetails.jsonl.gz` | | 每款遊戲的 Steam 商店 `appdetails` |
| `raw/steamspy_tags.jsonl`、`steamspy_all.json` | | SteamSpy 的 tag（含票數）與遊戲清單 |
| `raw/wikidata.json` | | Wikidata 資料：系列、系列作品群、類型、作曲、導演 / 設計師 |
| `raw/pool.json`、`pool_summary.json` | | 遊戲池挑選結果與排除理由 |
| `raw/review_counts.jsonl`、`review_counts_eval.jsonl` | | 每款遊戲每季的真實評論數（history；valid/test 的只用於評估權重） |

由這些檔案建出的知識圖譜另外放在 `data/processed/kg/`。

## 欄位

**互動**（`interactions*.csv.gz`）

| 欄位 | 內容 |
|---|---|
| `recommendationid` | 保留順序的評論流水號 |
| `author_steamid` | 加鹽後的使用者 hash；為了讓程式不用修改，保留原欄位名稱 |
| `appid` | 遊戲 |
| `pool` | 遊戲池（A / B） |
| `timestamp_created` | 評論時間（Unix time） |
| `period` | `history` < 2025-07-01 ≤ `valid` < 2026-01-01 ≤ `test` |
| `label` | 1 = 推薦（喜歡），0 = 不推薦 |
| `author_playtime_at_review` | 寫評論時的遊玩分鐘數 |
| `language` | 評論語言 |

冷啟動檔只有 `recommendationid`、`author_steamid`、`appid`、`timestamp_created`、`period`、`label` 這幾欄。

**測試題**（`questions/*.jsonl`）

```json
{"qid": "test-00000", "user": "<hash>", "target": 835960, "target_ts": 1771360649,
 "candidates": [50 個 appid，順序固定],
 "history": [{"appid": 1888930, "liked": 0, "ts": 1703972333}, ...]}
```

- `target`：使用者在該期間第一個喜歡的遊戲。
- 另外 49 個候選：均勻抽樣的負例，是使用者在任何期間都沒評論過、而且在 `target_ts` 當天或之前已上市的遊戲。
- `history`：只含 history 期間的評論。

**排名**（`runs/*.jsonl.gz`）

```json
{"qid": ..., "target": ..., "rank": <答案在 50 個候選中的名次>, "ranking": [前 10 名 appid]}
```

LLM 的 run 另外附上每一種候選順序的輸出。

**推薦理由**（`explain/*.jsonl.gz`）

```json
{"qid": ..., "recs": [10 個 appid], "reasons": [10 句理由]}
```

## 還原與重跑

```bash
# 在 steam-rec/steam-rec/ 下執行
mkdir -p data/processed data/raw
cp -r data/release/processed/* data/processed/
cp -r data/release/raw/* data/raw/
cat data/processed/interactions.csv.gz.part* > data/processed/interactions.csv.gz && rm data/processed/interactions.csv.gz.part*
gunzip data/processed/hybrid/train_questions.jsonl.gz data/processed/runs/*.gz data/processed/explain/*.gz data/processed/explain/kgscore/*.gz data/raw/appdetails.jsonl.gz
```

**能重跑的部分**
- 第 4 站之後的所有步驟：KG、KG scorer、baselines、Ours-H、LLM、報表。
- hash 處理保留了列的順序和評論的順序，所以 CF 模型和 co-like 邊都和原本完全一樣。這點已經驗證過：用公開資料建出的 `co_liked_with` 邊與原始的相同。

**不能重跑的部分**
- 第 1–3 站：爬取、清理、出題。這幾站需要原始評論。
- `build_questions` 抽樣前會先依使用者 id 排序，改用 hash 後會抽到不同的人。所以測試題直接公開實際使用的版本。

## 來源與使用條款

資料取自以下公開來源：
- Steam Web API `IUserReviewsService/GetAppReviews` 與商店 `appdetails`
- SteamSpy
- Wikidata（CC0）

僅供研究與教學使用。Steam 上的內容屬於 Valve 與各遊戲發行商。
