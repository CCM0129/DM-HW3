# CLAUDE.md — 專案交接文件（Steam 遊戲推薦系統，NYCU 資料探勘 HW3）

> 這份文件給 Claude Code 讀，記錄了到目前為止的所有設計決定與待辦事項。
> 作業規格全文：`docs/HW3_spec.pdf`（純文字版 `docs/HW3_spec.txt`，可直接 grep）。

## 與使用者的合作方式（重要）

- 使用者負責全部實驗，用一張 **RTX 4090（24GB）** 跑所有 LLM 實驗。2026-12-05 起論文與簡報交給其他組員，交接文件在 `docs/HANDOFF.md`（中文），對外說明在 `README.md`（2026-12-05 使用者要求 README 類文件全部改中文；程式、註解、報表仍為英文）；repo 已公開，結果報表複製在 `results/`（進版控）。
- 使用者希望**每一個環節都先討論、共同做決定**再實作：每一站開始前，列出要決定的事項、選項與取捨、你的建議，等使用者拍板後再寫程式。不要一次把後面幾站全部做完。
- 回覆用**繁體中文**；程式碼、註解、config、論文用英文。
- 規格評分重點是「設計有理由、比較公平、結論有數據支持」，不是模型複雜度。每個決定都要能寫進論文。

## 時程

| 日期 | 事項 |
|---|---|
| **2026-12-14（一）23:59** | E3 繳交 `HW3_<TeamID>.zip`（report PDF + 簡報），**不收遲交** |
| 2026-12-15（二） | 課堂報告，嚴格 8 分鐘 |

剩餘時間很緊，建議壓縮時程：
- 12/3–12/5：pilot → 完整爬取（可整晚跑）→ 清理、切分、候選集鎖定
- 12/6–12/9：KG 建構、四個 baselines、LLM ranker、validation 調參
- 12/10–12/11：test 只跑一次、bootstrap、slices、cases、成本；UI
- 12/12–12/14：論文（ACL 模板，≤6 頁）、簡報、打包

## 研究問題與核心設計（已決定）

**研究問題**：在相同候選集、相同 LLM 的條件下，把 Steam 商店的 metadata 處理成結構化知識（KG），能不能提升遊戲推薦品質？特別是在**新上市遊戲（冷啟動）**和**長尾獨立遊戲**上，CF 幾乎沒辦法處理這些情況。

**主方法**：LLM + KG 路徑（從使用者喜歡的遊戲，經由 developer / publisher / franchise / genre / category / tag 等關係，連到候選遊戲的路徑）。

**方法與 baselines**（固定候選集、固定 LLM，只改變資料處理方式）：

| 代號 | 方法 | 回答的問題 |
|---|---|---|
| B1 | MostPop（只用 history 期間的熱門度） | 不做個人化的下限 |
| B2 | BPR-MF（或 LightGCN） | 純 CF 在冷啟動上有多差 |
| B3 | LLM + 只給遊戲名稱 | LLM 自己的記憶能做到哪 |
| B4 | LLM + metadata 純文字（與 KG **相同的原始資訊**，平鋪成文字） | 「結構化」本身有沒有幫助（最關鍵的對照） |
| Ours | LLM + KG 路徑 | 主方法 |
| (選做) | LLM + LLM Wiki | 時間夠才做 |

**LLM 設定**：Qwen3-8B 等級（FP8，vLLM），關閉 thinking 模式，temperature 0，用 vLLM structured output（JSON schema）約束輸出格式 `[{"id": int, "reason": str}]`。可選：14B 做「換模型結論是否不變」的補充實驗。報告每位使用者的平均 tokens、秒數，以及 invalid output rate。

**Prompt 公平性**：KG 與 B4 每款候選遊戲的知識 token 預算要接近（規格要求差距 ±500 tokens 以內，並報告平均 token 數）。

## 資料（Stage 1，已決定）

- **互動來源**：Steam 使用者評論（有 `timestamp_created`，可以做時間切分）。**不用** `GetOwnedGames` 當互動資料，因為它沒有取得時間。
  - 主要 API：`IUserReviewsService/GetAppReviews`（新版，`input_json`，支援 `date_range_start/end`）
  - Fallback：`store.steampowered.com/appreviews/<appid>?json=1`（已 deprecated，沒有日期篩選）
- **Metadata**：`store.steampowered.com/api/appdetails`（約 200 次 / 5 分鐘）＋ SteamSpy `appdetails`（tags，每秒 1 次）。
- **遊戲池**（2026-12-03 pilot 後修正）：SteamSpy `all` 實際只回傳 2,369 款（page 從 0 開始，第 3 頁只有 370 款），而且後段並非依 owners 排序。改為**依 SteamSpy 評論數（positive+negative）排序，取 ≥200 則**（1,486 款），再用 `appdetails` 的發售日切分：
  - (A) 發售日 < 2025-07-01
  - (B) 2025-07-01 ≤ 發售日 < 2026-07-01（**不等於冷啟動**：26 款裡有 23 款 2025-07 前就以搶先體驗上架，history 期間已經有評論）
  - 2026-07 之後才發售、`type != game`、發售日無法解析 → 排除（理由記在 `data/raw/pool_summary.json`）
  - Limitation：SteamSpy 評論數是現在的累計數（包含測試期之後），用它選遊戲池有輕微的未來資訊，論文要寫。
- **時間範圍**：評論抓 2023-01-01 到 2026-06-30（UTC）。
- **爬取參數**：`languages=all`、`purchase_type=all`、預設過濾 review bomb、每款遊戲**每季最多 215 則**（14 季合計約 3,000 則），評論內文一併保存。
- **使用者門檻**：使用者決定 **≥3 則評論**（不是 5）。pilot 會同時報告 3 和 5 的數字；歷史短的使用者可以當作一個 slice。
- 使用者有 Steam 帳號，可以申請 Web API key（放在 `.env`，**不要 commit**）。

## 切分與測試題（Stage 3，2026-12-04 使用者全部照建議；設定在 `configs/eval.yaml`）

- History：[2023-01-01, 2025-07-01)：建 KG、訓練 CF、計算熱門度都**只能**用這段
- Validation：[2025-07-01, 2026-01-01)：調 prompt、知識預算、超參數
- Test：[2026-01-01, 2026-07-01)：所有設計定案後**只跑一次**
- 測試題目：每位使用者在該期間的第一則好評當答案，加上 49 個 negative，組成 **1+49 候選集**。候選集存成檔案（`data/processed/questions/{valid,test,coldstart}.jsonl`，`python -m scripts.build_questions`），所有方法共用。
  - 使用者資格：history 評論 ≥2。**使用者 profile 只用 history 期間**（不含 valid），與 KG / CF / 熱門度一致。
  - Negatives：從使用者在**任何期間**都沒互動過、而且在答案日期當天或之前已發售的遊戲中**均勻**抽樣（seed 42）。熱門度加權抽樣可以時間夠再當補充實驗。
  - 抽樣人數：valid 500 人（只用來調參）、test 2,000 人（只跑一次）、**冷啟動測試集**最多 2,000 人（分開報告）。
  - 冷啟動測試集：答案是使用者在 test 期間第一個給好評的冷啟動遊戲。用 `scripts/crawl_coldstart.py` 對冷啟動遊戲補抓 valid/test 期間的評論，**不設上限**（存在 `data/raw/reviews_coldstart/`）。只用在這個測試集，主測試集仍使用有上限的資料，以免冷啟動遊戲在主測試集中比例過高。
- **熱門度**：有上限的爬取讓 508 款遊戲的數量卡在上限，所以改用 `scripts/crawl_counts.py` 抓每款遊戲每個 history 季的真實評論數（API 的 `total_matching`），存在 `data/raw/review_counts.jsonl`。MostPop 和長尾 slice 都用這個數字，取代 SteamSpy 的累計數。
- 指標：HR@10、NDCG@10、MRR，再加上 Coverage 和長尾佔比；mean ± std 或對使用者做 bootstrap 95% CI。
- Slices：新遊戲（冷啟動）、長尾、使用者歷史長短。

**Leakage 規則**（規格會扣分）：
- 測試期的互動、熱門度、評論都不能進入任何處理後的資料（KG、特徵、prompt）。
- 社群 tags 是現在的快照，可能包含測試期之後的資訊 → 要嘛只用發售時就有的欄位，要嘛在 Limitations 說明。這個 Stage 4 再決定。
- LLM 預訓練可能記得熱門遊戲 → 在 §6 討論；測試期在多數模型的訓練截止日之後是有利的論點。

## KG 設計（Stage 4，2026-12-04 決定；程式 `src/kg/build.py`、`python -m scripts.build_kg`）

10 種關係，**只放內容資訊**（沒有共同喜好、熱門度、好評率這類從互動算出來的邊）：

| 關係 | 來源 | 備註 |
|---|---|---|
| `developed_by` / `published_by` | appdetails | 名稱正規化（去掉 Inc./Ltd. 等），移植版的掛名（例如 "Feral Interactive (Mac)"）丟掉 |
| `has_genre` | appdetails | Steam 的 21 個 genre |
| `has_mode` | appdetails categories | 只保留玩法相關的（單人、co-op、PvP、MMO、VR、手把、模組、內購）；成就、雲端存檔、交易卡等丟掉 |
| `has_tag` | SteamSpy `appdetails` | 依投票數取前 10 個，跳過與 Steam genre 重複的。**是現在的快照，論文 Limitations 要寫** |
| `in_series` | Wikidata P179 | 用 Steam appid（P1733）對應 |
| `in_franchise` | Wikidata P8345 + P1434 | 跟 series 重複的去掉 |
| `has_fine_genre` | Wikidata P136 | 221 種，例如 Metroidvania、soulsvania |
| `composed_by` | Wikidata P86 | |
| `created_by` | Wikidata P57 導演 + P287 設計師 | |

- 公司和人物共用同一種節點（`agent:`），讓 Edmund McMillen 能把 Mewgenics 和 The Binding of Isaac 連起來。
- 使用者另外考慮過但沒選的：from_country、engine、年代、價格、成人內容、history 好評率、熱門度、共同喜好。
- 公平性：B4 拿到**完全相同的 triples**，只是改寫成文字；兩者的差別只在 Stage 5 的路徑結構。
- 輸出：`data/processed/kg/`（triples.tsv、games.tsv、kg_stats.json、example.md），裡面沒有使用者資料，所以要 commit。

## 模型輸入（Stage 5，2026-12-04 使用者全部照建議；程式 `src/rec/`）

- **共用模板**（B3 / B4 / Ours 都一樣）：使用者歷史（全部列出，標喜歡 / 不喜歡）＋候選遊戲（依第 3 站固定的隨機順序，編號 #1–#50）＋任務＋格式。prompt 用英文。只有 knowledge 區塊不同。
- **Ours（KG）**：每個候選遊戲列出前 K 條兩步路徑（歷史遊戲 → 共用節點 ← 候選），同一個節點合併成一行，例如 `series: Hollow Knight <- liked: Hollow Knight`。依節點 IDF（log N/度數）排序。負評遊戲的路徑也放，標成 disliked。沒有任何路徑的候選標成 `(no connection to the user's history)`。**K 在 valid 集上從 {3, 5, 8} 選。**
- **B4（純文字）**：每款歷史遊戲和候選遊戲各自依 IDF 列出前 n 個屬性。n 對每一題自動選，讓 prompt 長度跟同一題的 KG prompt 最接近（規定 ±500 tokens，`prompt_text_matched`）。兩邊用同樣的 IDF 排序規則，差別只在「已經針對使用者連好的路徑」和「各遊戲自己的描述」。
- **B3（只有名稱）**：只列名稱，沒有 knowledge。
- **輸出**：`[{"id": 1–50, "reason": ≤25 字}]` × 10，用 vLLM structured output（JSON schema）限制格式。重複或不合法的 id 去掉後，用候選原本的順序補滿；記錄 invalid rate。完整排序 = LLM 的前 10 名＋其餘依候選原本的順序。
- **B5（KG-overlap，不用 LLM，使用者同意新增）**：候選遊戲和使用者喜歡的遊戲共用節點的 IDF 總和。用來回答「LLM 讀 KG 有沒有比單純用 KG 打分更好」。valid：HR@10 0.424 [0.380, 0.464]（隨機是 0.200）。
- **LLM**：Qwen/Qwen3-8B-FP8，vLLM，thinking 關閉，temperature 0，seed 42，max_model_len 16384。環境：conda `steamrec`（Python 3.12），見 `requirements-llm.txt`。

### Valid sweep 結果（2026-12-04，500 題，50 選 10 單階段；`data/processed/runs/valid_*`）

| 方法 | HR@10 [95% CI] | NDCG@10 | MRR | prompt tokens | 秒/人 |
|---|---|---|---|---|---|
| 隨機 | 0.200 | | | | |
| B3 names | 0.268 [0.228, 0.308] | 0.135 | 0.123 | 587 | 0.21 |
| B4 text（對齊 K=3） | **0.344** [0.300, 0.386] | 0.176 | 0.151 | 3,029 | 0.90 |
| B4 text（對齊 K=5 / 8） | 0.322 / 0.304 | 0.164 / 0.154 | | 4,358 / 4,756 | 1.2 |
| KG K=3 / 5 / 8 | 0.278 / **0.300** / 0.284 | 0.137 / 0.149 / 0.139 | 0.12–0.13 | 3,032 / 4,545 / 6,230 | 0.7 / 1.1 / 2.2 |
| B5 KG-overlap（無 LLM） | **0.424** [0.380, 0.464] | 0.236 | 0.206 | — | ~0 |

invalid JSON 全部 0%，少於 10 個合法 id ≤0.4%。診斷（scratchpad 腳本，Stage 7 要搬進 `src/analysis/`）：
- **資訊不是瓶頸**：只用 KG prompt 裡看得到的 top-5 路徑做 IDF 加總，HR@10 就有 0.416 → LLM 沒有整合好路徑證據。
- **位置偏誤**：KG K=5 答案在候選 #1–10 時 HR 0.15、#11–20 時 0.41；B4 答案在 #41–50 時 0.14。不同方法的偏誤型態不同，會干擾比較。
- **熱門偏誤**：LLM 選的遊戲在題內熱門度百分位 0.56–0.58，答案是 0.49。
- **長度對齊**：B4 只有 K=3 能 100% 在 ±500 內；K=5 83.8%、K=8 38%（KG prompt 每條路徑都重複列歷史遊戲名稱，B4 列出全部屬性仍比較短）。
- **融合沒用**：B5 + LLM 的 RRF 最好 0.430（≈ B5）。B5 HR@20 = 0.624；模擬「LLM 在 B5 前 20 名內的偏好優先」得 0.42–0.44。
- 這組單階段結果保留在論文當作實驗 1（「8B LLM 從 50 個候選中挑選，輸給簡單的 KG 打分」＋位置偏誤診斷）。重現：`--shortlist 0 --orders 1 --names-per-path 0`。

### 兩階段重排（2026-12-04 使用者照建議決定；設定在 `configs/eval.yaml` 的 `llm`，程式 `src/rec/rerank.py`）

1. **第一階段**：B5 對 50 個候選打分，取前 20 名（valid 上 B5 HR@20 = 0.624）。三種 LLM 方法（B3/B4/KG）重排**同一份**前 20 名，所以三者都間接用到 KG；比較的問題變成「同一份候選短名單下，KG 輸入能不能幫 LLM 排得更好」，B5 本身也是 baseline。
2. **位置偏誤**：每題用 3 種隨機順序（seed 由 qid 決定，三種方法共用）各問一次，每次前 10 名給 Borda 分數（第 1 名 10 分 … 第 10 名 1 分），加總後排序；同分依 B5 順序。最終排序 = 重排後的 20 名 + 其餘 30 名依 B5 順序。
3. **長度對齊**：KG 每條路徑每一側（liked / disliked）最多列 3 款歷史遊戲，其餘寫 `(+N more)`。離線檢查：前 20 名下 B4 在 K=3 時 100%、K=5 時 99.5% 在 ±500 tokens 內。K 從 {3, 5} 以 valid NDCG@10 選。
4. 執行：`python -m scripts.run_llm --set valid --runs names kg:3 kg:5 text:3 text:5`（模型只載入一次），輸出 `data/processed/runs/valid_rr20x3_*`。

**兩階段 valid 結果（2026-12-04 19:42；第一次在 18:52 因 WSL 虛擬機被關掉而中斷，用 `--skip-existing` 重跑）**

| 方法 | HR@10 [95% CI] | NDCG@10 | MRR | prompt tokens/次 | 秒/人（3 次） | 單次呼叫 HR@10 |
|---|---|---|---|---|---|---|
| B5 前 20 名本身的順序 | **0.424** [0.380, 0.464] | **0.236** | 0.206 | — | ~0 | — |
| B3 names | 0.388 [0.344, 0.430] | 0.196 | 0.167 | 314 | 0.39 | 0.346 |
| B4 text（對齊 K=3 / 5） | 0.422 / 0.412 | 0.224 / 0.216 | 0.191 / 0.184 | 1,302 / 1,954 | 0.92 / 1.33 | 0.380 / 0.395 |
| KG K=3 / 5 | 0.348 / 0.372 | 0.171 / 0.183 | 0.149 / 0.156 | 1,301 / 1,977 | 0.88 / 1.31 | 0.327 / 0.326 |

- 前 20 名的召回率 0.624；在前 20 名裡隨機挑 10 個的 HR@10 = 0.312。KG prompt 每次呼叫只有 0.327，幾乎等於隨機；names 0.346、text 0.38–0.40 有用到 LLM 自己的知識。
- 長度對齊：K=3 100%、K=5 99%（平均差 37 tokens，最大 722）。invalid JSON 0%。
- 兩階段讓所有 LLM 方法都進步（names 0.268→0.388、text 0.344→0.422、KG 0.300→0.372），但沒有一個超過 B5。
- 倒序列出候選（例如 #18, 19, 17, 15…）只佔 KG 呼叫的 2.7%，不是主因；KG 的第 1 名平均在第 12 個位置（其他方法 9–10），有輕微的近因偏誤。
- 離線融合（Borda + λ×B5 分數）：text 最好 0.456 / NDCG 0.244（λ=2），KG 最好 0.424，都在 B5 的 CI 內。
- 三種設定（單階段、兩階段、融合）結論一致：**KG 路徑放進 prompt < metadata 文字放進 prompt；B5（KG 直接打分）最強。**

**最後一版 KG prompt（kga：路徑＋候選自身屬性，使用者 2026-12-04 決定「再改一次，沒進步就回頭審視前幾站」）**
- kga K=3：HR@10 0.364 [0.322, 0.404]、NDCG 0.188；對齊的 B4（texta K=3）：0.428 [0.386, 0.470]、NDCG 0.227。成對比較 kga 獨中 31 題、B4 獨中 63 題。K=5 時 B4 屬性用完、只有 80% 能對齊 ±500 → 只跑 K=3。**沒有進步。**

### 回頭審視（2026-12-04，離線分析，scratchpad 腳本）
- **關係消融（B5，valid）**：只用 tag = 0.424（等於全部）；拿掉 tag → 0.330；拿掉 mode → 0.452、拿掉 genre → 0.436（反而變好）；series/franchise/composer/creator 影響 ≈ 0。IDF 把罕見但和喜好無關的實體（publisher、developer、Wikidata 怪類別如 "Christmas video game"）排在前面。
- **共現 CF（只用 history 好評，item cosine）**：HR@10 0.536、NDCG 0.300，遠高於 B5；兩者互補（HR@20：B5 0.624、CF 0.760、任一命中 0.864）。B2 在主測試集上很可能是最強的。
- **評估分布**：每季上限讓答案在遊戲間接近均勻 → 熱門先驗被懲罰。用真實熱門度重新加權（代理權重，有效樣本只有 51）：B5 0.367、CF 0.463、兩階段 names 0.460、text 0.473、KG 0.419 → LLM 方法反超 B5。
- **理由的 grounding**（每題第一個順序，實體字串比對）：理由提到的 KG 實體確實屬於該候選：names 46%、text 74%、KG 74%、kga 74%、texta 76%；提到的是「候選與使用者歷史真正共有」的實體：names 24%、text 32%、texta 41%、**KG 73%**、kga 68% → KG 的價值在「可驗證、個人化的理由」，不在排序。
- 規格：「Recommender model: any model (CF, GNN, LLM, or hybrid); an LLM is not required」；理由是貢獻時要評估解釋品質（human rating 或 LLM-as-judge）。

## 方案 P（2026-12-04 晚上使用者決定；目標 12/5 前完成所有訓練與 test）

使用者的時程要求：今天或最晚 12/5 完成模型訓練與測試，之後留時間做報告。GPU 功率上限已由使用者設為 320 W（電腦常黑屏／藍屏，見 memory）。

- **主方法 = KG scorer**（`src/rec/kg_scorer.py`、`python -m scripts.train_kg_scorer`）：
  - KG 新增 `co_liked_with`（遊戲—遊戲，history 好評的 item cosine，min_co=5，保留全部鄰居；`data/processed/kg/co_liked.tsv`，只有遊戲之間的統計，沒有使用者資料）。
  - 特徵：10 種內容關係各自的共有實體 IDF 加總（只看喜歡的歷史遊戲）、co_liked cosine 加總、不喜歡遊戲的內容重疊。
  - 權重：內容權重用 history 內部的時間切分學（profile < 2025-01-01、答案 = [2025-01-01, 2025-07-01) 第一個好評，20,000 題，logistic regression，co_liked 邊只用 2025 前的資料）；co_liked 權重 = 64，在 valid NDCG@10 上從 {0…256, ∞} 選。其他設定（top_n {20,100,全部}、min_co {2,5}）也在 valid 上選。
  - **冷啟動處理（bug fix，要在論文揭露）**：第一版在冷啟動 test 集上比自己的「只用內容」消融差很多（0.255 vs 0.407）——沒有 co_liked 邊的遊戲分數尺度太小，全被壓到最後。這是在 test 上發現的，所以：(1) 新增 `coldstart_valid` 題組（valid 期間第一個喜歡的冷啟動遊戲，500 題；Silksong / FFT 在 valid 期間發售），(2) 試過線性迴歸補值（太小）、分位數校正（大多變 0）、γ 放大（會「把冷啟動遊戲推到最前面」鑽題組的漏洞，不採用），(3) 採用**無參數**的放置法：沒有邊的遊戲依「內容分數在本題的百分位」取暖遊戲完整分數的同一分位；暖遊戲順序完全不變。修正前的版本保留為 `kgscore_nocold`。
- **LLM 的角色**：只寫推薦理由（`src/rec/explain.py`、`scripts/run_explain.py`），比較 KG 路徑 / 對齊長度的 metadata 文字 / 只有名稱三種輸入的理由品質（test、cold-start 各 500 題）。
- **實驗 2（「知識放進 prompt」）**：兩階段 LLM 重排（names、kga:3、texta:3，B5 前 20 名）照原設計凍結，test 與 cold-start 各跑一次。
- **Baselines**：B1 MostPop（真實 history 好評數）、B2 BPR-MF（三輪 grid，記錄在 `runs/bpr_tuning_round*.json`）、B2b ItemKNN（item cosine，無門檻）、B5 KG-overlap。`python -m scripts.run_baselines`。
- **熱門度加權評估**：`scripts/crawl_counts.py --eval-periods` 抓 valid/test 每季真實評論數（`data/raw/review_counts_eval.jsonl`），只拿來當評估權重。
- 報表：`python -m scripts.report` → `data/processed/report/tables.md`。

| HR@10 / NDCG@10 | valid | coldstart_valid | test | coldstart (test) |
|---|---|---|---|---|
| B1 MostPop | 0.130 / 0.053 | 0 / 0 | 0.133 / 0.055 | 0 / 0 |
| B2 BPR-MF（round 3：dim 128、reg 0.03、51 epochs） | 0.548 / 0.318 | 0 / 0 | 0.503 / 0.282 | 0 / 0 |
| B2b ItemKNN | 0.536 / 0.300 | 0.002 / 0.001 | 0.502 / 0.281 | 0.003 / 0.001 |
| B5 KG-overlap | 0.424 / 0.236 | 0.356 / 0.197 | 0.400 / 0.217 | 0.349 / 0.179 |
| **Ours KG scorer** | **0.550 / 0.321** | 0.474 / 0.237 | **0.501 / 0.286** | **0.407 / 0.194** |
| 消融：只用內容 | 0.452 / 0.252 | 0.484 / 0.257 | 0.427 / 0.232 | 0.407 / 0.208 |
| 消融：只用 co_liked | 0.478 / 0.282 | 0.064 / 0.022 | 0.454 / 0.265 | 0.076 / 0.028 |
| 修正前（nocold） | 0.558 / 0.325 | 0.268 / 0.119 | 0.506 / 0.290 | 0.255 / 0.102 |

### 實驗 2 與推薦理由結果（2026-12-05 00:20 完成）

| LLM 兩階段重排（B5 前 20 名） | test HR@10 / NDCG@10 | coldstart HR@10 / NDCG@10 |
|---|---|---|
| B3 names | 0.392 / 0.202 | 0.295 / 0.158 |
| B4 metadata text（對齊 kga:3） | 0.425 / 0.220 | 0.474 / 0.267 |
| KG 路徑（kga:3） | 0.367 / 0.180 | 0.389 / 0.207 |

推薦理由（Ours 前 10 名，test / coldstart 各 500 題，`data/processed/explain/*_eval.json`）：

| 理由輸入 | 實體屬於該遊戲 | 實體是「遊戲與使用者歷史共有」 | 理由點名使用者玩過的遊戲 | judge 個人化 | judge 具體性 |
|---|---|---|---|---|---|
| KG 路徑 | 0.647 / 0.706 | **0.546 / 0.616** | **0.695 / 0.769** | 3.60 / 3.55 | 3.94 / 3.99 |
| metadata 文字（±500 對齊 98.8%） | 0.577 / 0.579 | 0.251 / 0.238 | 0.325 / 0.308 | 2.86 / 2.84 | 3.34 / 3.38 |
| 只有名稱 | 0.488 / 0.473 | 0.247 / 0.231 | 0.441 / 0.464 | 3.62 / 3.53 | 4.13 / 4.09 |

- judge 有明顯位置偏誤（A/B/C 個人化平均 2.93 / 3.28 / 3.87；已用隨機順序平均掉），而且是同一個 Qwen3-8B → 只當輔助證據；KG − text 個人化 +0.74 [0.62, 0.86]。names 的分數高可能是 judge 偏好流暢、篇幅相近的文字，grounding 顯示 names 的理由有一半實體不屬於該遊戲（幻覺）。
- 2026-12-05 00:49 又一次藍屏 0x116（GPU 閒置、320 W），開機後 WSL 內 `nvidia-smi` 顯示「GPU access blocked by the operating system」。所有 GPU 工作在當機前已完成。

### 補做實驗（2026-12-05 03:30 完成；使用者「照建議」做 B→C→D→A，之後決定「先修正並重跑」）

- **B. EASE**（`src/rec/baselines.py` 的 `EASE`）：λ 在 valid 掃 {10…100000}，結果很平，選 3000。test 0.511 / 0.290，和 BPR、ItemKNN、Ours 打平。
- **C. 歷史加權**（`kg_scorer.history_weighter`，遊玩時數 log1p 或最近程度 γ^k，每人正規化成平均 1）：valid 沒有提升（最好 recency 0.85：HR 0.562 / NDCG 0.319，基準 0.550 / 0.321）→ 負面結果，主方法不加權。
- **A. 混合模型 Ours-H**（`src/rec/hybrid.py`、`scripts/train_hybrid.py`）：LightGBM LambdaRank，特徵 = KG content（10 種關係 + disliked）+ co_liked（sum/max/最近/時數加權/disliked）+ ItemKNN + EASE + BPR + cold flag + 歷史長度。訓練 = history 內 23,699 題虛擬題（2025-01-01 前的資料建模型）；10% 虛擬題 early stopping。模型和特徵都快取在 `data/processed/hybrid/`。
  - valid 選擇（4 組）選到 full_ctx（多了熱門度和發售天數）/ 31 leaves / 冷啟動用原始分數。
  - **修正（揭露）**：valid 端的兩個檢查顯示這兩個選擇在鑽題組的漏洞：熱門度加權 valid HR@10 full_ctx 0.442 vs full 0.565（每款遊戲評論數有上限 → 學到「越冷門越可能是答案」）；全遊戲排序 coldstart_valid HR@20 原始分數 0.044 vs KG scorer 0.096（抽樣題組裡只有答案是新遊戲）。最終 = `full` + KG scorer 的 cold placement。**修正前 test 已經跑過**，修正前版本保留為 ablation `hybrid_ctx`。
- **D. 全遊戲排序**（`scripts/eval_full_catalogue.py` → `data/processed/report/full_catalogue.{md,json}`）：候選 = 出題時負例的全部來源（目標日前已發售、使用者沒評論過，約 1,400 款）。

| test | 抽樣 HR@10 / NDCG@10 | 熱門度加權 HR@10 | 全遊戲 HR@20 / NDCG@20 | coldstart HR@10 |
|---|---|---|---|---|
| BPR | 0.503 / 0.282 | 0.388 | 0.104 / 0.046 | 0 |
| EASE | 0.511 / 0.290 | 0.361 | 0.116 / 0.053 | 0 |
| Ours（KG scorer） | 0.501 / 0.286 | 0.386 | 0.113 / 0.051 | 0.406 |
| **Ours-H（混合）** | **0.558 / 0.323** | **0.412** | **0.126 / 0.056** | 0.406 |
| Ours-H 只用 CF 特徵 | 0.543 / 0.308 | 0.386 | 0.118 / 0.052 | 0.406 |
| 修正前（hybrid_ctx） | 0.574 / 0.332 | 0.371 | 0.138 / 0.062 | 0.511（漏洞） |

- 配對差距（test）：Ours-H − BPR 抽樣 ΔNDCG@10 +0.040 [0.028, 0.052]、全遊戲 ΔNDCG@20 +0.010 [0.005, 0.014]；− EASE +0.033 [0.024, 0.042]、全遊戲 +0.003 [−0.000, 0.006]（**全遊戲排序下和 EASE 打平**）；− Ours +0.037 [0.029, 0.046]、全遊戲 +0.005 [0.002, 0.008]。
- KG 在混合模型裡有貢獻：拿掉 KG 特徵，抽樣 NDCG 0.323 → 0.308。冷啟動仍靠 KG content（Ours-H 冷啟動 = Ours）。
- 重新訓練的 BPR 和原 baseline 在 valid 完全一致（0.548 / 0.3175）。

**主方法改為 Ours-H（2026-12-05 使用者決定「照建議」）**：報表的 Δ 欄（`scripts/report.py` OURS、`eval_full_catalogue.py`）改成 Ours-H − method；KG scorer 改稱「Ours-H 的冷啟動 fallback」，它的 content / co_liked / nocold 仍當 ablation。
- 推薦理由實驗改成替 **Ours-H 前 10 名**重跑（2026-12-05 使用者照建議；`run_explain.py` / `eval_explain.py --ranker hybrid` 為預設，舊的 KG scorer 版本在 `data/processed/explain/kgscore/`，`--ranker kgscore` 可重現）。兩版結論相同：

| Ours-H 前 10 名（test / coldstart，各 500 題） | 實體屬於該遊戲 | 遊戲與使用者歷史共有 | 點名玩過的遊戲 | judge 個人化 | judge 具體性 |
|---|---|---|---|---|---|
| KG 路徑 | 0.646 / 0.708 | **0.541 / 0.604** | **0.699 / 0.755** | 3.56 / 3.59 | 3.91 / 3.94 |
| metadata 文字（±500 對齊 99.0% / 99.8%） | 0.568 / 0.571 | 0.241 / 0.224 | 0.315 / 0.293 | 2.81 / 2.75 | 3.33 / 3.35 |
| 只有名稱 | 0.489 / 0.479 | 0.235 / 0.214 | 0.456 / 0.476 | 3.57 / 3.55 | 4.09 / 4.11 |

  KG − text 個人化：test +0.75 [0.63, 0.86]、coldstart +0.84 [0.73, 0.96]。judge 位置偏誤仍在（A/B/C 2.93 / 3.27 / 3.74）。invalid JSON 0。成本：KG prompt 716 tokens、0.23 秒 / 使用者（batched）。

### Tag 敏感度分析與案例（2026-12-05，使用者要求「另外兩件事先做」）

**Tag 敏感度**（`scripts/tag_sensitivity.py` → `report/tag_sensitivity.md`）：SteamSpy tag 是現在的快照，含 valid/test 期間的投票（違反「處理後資料不含 test 期資訊」）。拿掉全部 13,795 條 has_tag 邊，其他設計凍結（KG scorer 權重不變；Ours-H 同超參數重訓）。只是敏感度檢查，不改主方法。

| test NDCG@10 | 有 tag | 無 tag |
|---|---|---|
| Ours-H | 0.323 | 0.312 |
| Ours-H − BPR | +0.040 [0.028, 0.052] | +0.030 [0.019, 0.040] |
| Ours-H − EASE | +0.033 [0.024, 0.042] | +0.022 [0.013, 0.031] |
| Ours-H − Ours-H w/o KG | +0.015 [0.008, 0.022] | +0.004 [−0.001, 0.010]（不顯著） |
| coldstart HR@10（Ours-H） | 0.406 | 0.485 |
| coldstart_valid HR@10 | 0.484 | 0.300 |

- 結論：主要結論（Ours-H 贏 BPR/EASE；冷啟動 KG 遠勝 CF）不靠 tag 也成立。但**一般遊戲上 KG 特徵帶來的增量主要來自 tag**；而且 Ours-H 贏 CF baseline 的大部分來自「把多個 CF 訊號用 LTR 組合」（w/o KG 已是 0.308）。論文要照實寫。
- 冷啟動方向依遊戲而異（content-only HR@10，有 / 無 tag）：Silksong 0.467 → 0.294（靠 Metroidvania、Souls-like 等 tag）；Mewgenics 0.387 → 0.566（無 tag 時靠開發商 Edmund McMillen 與 Wikidata 細分類型 roguelike / tactical RPG）；FFT 0.373 → 0.339。所以 tag 快照沒有系統性地抬高 test 冷啟動成績。

**案例**（`scripts/cases.py` → `report/cases.md`，依規格 p.17：所有方法名次、R 編號、helps / hurts / differs）：
- R1 KG 內容關係在缺 co-like 證據時補上連結（C1 Dragon Age: The Veilguard：Ours-H 3、w/o KG 16、BPR 39）。
- R2 目標只和使用者共有很泛的特徵時，KG 會把共有特定 tag 的錯誤遊戲排上來（C2 MechWarrior 5：Ours-H 11、w/o KG 2；錯的第一名 American Truck Simulator 共有 Economy、Relaxing）。
- R3 新遊戲只有內容關係（C3 Mewgenics：CF 全部 48–50、Ours-H 1、LLM names >10）。
- R4 LLM 讀 metadata 文字能用 KG 路徑以外的描述（C4 Mewgenics：LLM text 3、Ours-H 18）。
- 共同模式（test 全部 2,000 題，Ours-H vs w/o KG）：KG 幫上忙 119 題、害到 89 題；幫上忙的題目 73% 目標和使用者喜歡的遊戲沒有 co_liked 連結（兩者都中的只有 24%）；害到的題目目標最好的內容路徑 IDF 平均 2.02（幫上忙 3.12）。→ 第一個改進：路徑分數加上 IDF 門檻 / 只在缺 CF 證據時用 KG。
- 理由的幻覺例子：C3 metadata 文字版說 Mewgenics 和 The Last Spell 同開發商（錯）；C1 names 版把 Veilguard 連到 Spider-Man 的敘事（資料沒有）。

## 目前進度

| 站 | 內容 | 狀態 |
|---|---|---|
| 1 | 資料蒐集 | **完成**（2026-12-04 06:15）：1,411 款（A 1,385 / B 26），347 萬則評論，51,256 個請求 0 次 429 |
| 2 | 清理與互動定義 | **完成**：`data/processed/{interactions.csv.gz, games.csv, clean_stats.json}` |
| 3 | 切分與測試題 | **完成**：`data/processed/questions/{valid,test,coldstart}.jsonl`；真實評論數（`crawl_counts`）完成，14,110 筆 |
| 4 | KG 設計 | **已決定**，見上面的「KG 設計」 |
| 5 | 模型輸入 | 方案 P → 2026-12-05 主方法改為 Ours-H（KG + CF 混合 LTR，冷啟動用 KG scorer）+ LLM 用 KG 路徑寫理由；實驗 2 的 LLM 重排凍結 |
| 6 | Baselines 實作 | **完成**：MostPop、BPR-MF、ItemKNN、EASE、B5；補做實驗 A–D 完成，主方法加上 Ours-H（見「補做實驗」） |
| 7 | 評估與分析 | 進行中（2026-12-05 使用者照建議，人工檢查 50 題）：案例 `scripts/cases.py` → `report/cases.md`（3 個：BPR 沒中的一般命中、Mewgenics 冷啟動命中、失敗例）；成本 `scripts/build_cost.py` → `report/build_cost.md`；人工檢查表 `scripts/make_manual_sheet.py` → `annotations/manual_check.xlsx`（40 test + 10 coldstart，每題 A/B/C 三個理由盲測，標 supported / personal；2026-12-05 對照規格把 correct（可用外部知識）改成 supported（只能用表內資料：遊戲全部 KG 特徵、與使用者遊戲共有的特徵、co-liked 資料），樣本不變；對照表 `manual_check_key.json` 不要給標記者看）；2026-12-05 使用者在對話中逐題標完 50 題（`scripts/record_label.py` 寫入 xlsx + `annotations/manual_labels.jsonl`），結果 `annotations/manual_check_results.json`：supported KG 0.72 [0.58, 0.84] / text 0.12 / names 0.34；personal KG 1.00 / text 0.40 / names 0.64；KG − text supported +0.60 [0.42, 0.74]、personal +0.60 [0.46, 0.74]。注意：supported 是對照 KG 結構化資料判斷，text 版本讀的是 metadata 文字，其描述性內容（如 storytelling）在表內找不到，對 text 較嚴，論文要說明；單一標記者（作者本人，對 A/B/C 盲）；第 1 題曾當示範；第 29 題後使用者明訂「連結依據至少部分是真共有特徵才給個人化 1」；論文的 LLM 記憶與限制討論待寫 |
| 8 | UI（Streamlit） | 待討論 |
| 9 | 論文與簡報 | 2026-12-05 使用者決定交給其他組員；已寫 `docs/HANDOFF.md`、`README.md`、repo 根目錄 README；`scripts/prompt_example.py` → `report/examples.md`（§4/§5 例子）。2026-12-05 公開資料集 `scripts/release_data.py` → `data/release/`（steamid → sha256(DATA_SALT+id)[:16]，salt 在 .env；recommendationid 改成保序 9 位編號；不含評論內文；interactions 分 3 段 gzip（GitHub 50MB）；已驗證 co_liked 邊與原始完全相同）。待辦：Team ID、repo 公開 |

## Pilot 結果（2026-12-03，100 款遊戲，請求間隔 0.5 秒）

- 3,693 個請求，0 次 429，每款遊戲約 23 秒 → 完整爬取（約 1,400 款）約 12 小時。新版 review API 匿名可用，不需要 API key。
- 220k 則評論、214k 位使用者；≥3 則的使用者 646 人（≥5 只有 47 → 確認用 ≥3）。子抽樣顯示 ≥3 則使用者數約隨遊戲數的 2.5 次方成長，完整遊戲池的可用測試使用者會遠多於 LLM 跑得完的量 → Stage 3 要抽樣測試使用者。

## Stage 2 決定（2026-12-03，使用者全部照建議）

1. `voted_up` = 喜歡。只有好評當預測答案；負評保留在使用者歷史中，prompt 裡標成「不喜歡」。
2. 剔除 `received_for_free` 和 `refunded` 的評論（pilot 中約 2.4%）。
3. 使用者資格：history 期間評論數 ≥2（好評負評都算），而且在 valid/test 期間有 ≥1 則好評（= 「≥3 則」；只看 history 計數，避免用到未來資訊）。
4. 不對遊戲做 k-core（互動少的遊戲正是冷啟動和長尾 slice）。只對使用者設門檻。
5. 不做遊玩時數過濾，只在報告中列出分布（完整資料：中位數 13.8 小時，p10 為 2.4 小時）。
6. **冷啟動用資料定義**（2026-12-04 使用者決定）：遊戲在**清理前**的 history 評論數 ≤ `slices.cold_start_max_history`（預設 0），**不看**商店發售日。用清理前的數字，是因為 Captain Spirit（免費遊戲）的評論全部都是 `received_for_free`，被清理掉之後會被誤判成冷啟動。熱門度、長尾也一律只用 history 計算。

## 清理後的數字（2026-12-04）

- 3,372,049 則評論（history 239 萬 / valid 49 萬 / test 49 萬），2,587,954 位使用者，好評率 86.9%；剔除 free 84,402 則、refunded 15,474 則。
- 符合資格的使用者：history ≥2 有 272,406 人；valid 27,751 人、test 23,005 人 → 遠多於 LLM 跑得完的量，Stage 3 要抽樣。
- 冷啟動（清理前 history = 0）只有 3 款：Silksong、FF Tactics Ivalice Chronicles、Mewgenics（2026-02 發售，只在 test 期有評論）。有上限的資料中，答案是冷啟動遊戲的題目只有 valid 59 題、test 60 題 → Stage 3 對這 3 款補抓 valid/test 期間的評論，不設上限（Silksong 40.9 萬、Mewgenics 5.0 萬、FFT 6,383 則）。
- **測試題（2026-12-04 產生）**：valid 500 題（可用使用者 27,751 人）、test 2,000 題（23,005 人，答案涵蓋 904 款遊戲）、冷啟動 2,000 題（3,739 人；答案：Mewgenics 1,431、Silksong 510、FFT 59）。冷啟動結果實際上幾乎只由 2 款遊戲決定，報告時要**分遊戲列出**，並在 Limitations 說明。
- 注意：每季上限 215 則，所以 `n_history` 是「爬到的數量」，最高約 2,150，不是真實熱門度。

**下一步**：所有訓練與 test 都已完成（`data/processed/report/tables.md`）。剩下：第 7 站案例（≥3）與分析文字、第 8 站 UI（用預先算好的結果，不需要 GPU）、第 9 站論文與簡報、steamid 加鹽 hash、repo 公開。

```bash
pip install -r requirements.txt
cp .env.example .env
python -m scripts.pilot --probe-only   # 確認哪個 review API 能用
python -m scripts.pilot --n-games 5    # 小規模試跑
python -m scripts.pilot                # 100 款遊戲，最多約 70 分鐘，可中斷後續跑
python tests/test_crawl_mock.py        # 離線 mock 測試
```

注意：pilot 只有 100 款遊戲，算出的使用者重疊是**下限**，完整遊戲池的重疊會多很多。
尚未驗證的地方：新版 API 的 `date_range_end` 是否包含端點（目前傳 `hi - 1`）、匿名使用時的實際 rate limit。probe 會自動檢查日期篩選有沒有生效，沒生效就換成舊版 API。

## UI 規劃（Stage 8 再細談）

Streamlit：
1. 測試使用者模式（簡報主力）：顯示歷史（封面、好評/負評），並排比較 B3 / B4 / KG 的 Top-10 與理由，標出隱藏答案的排名，用 pyvis 畫 KG 路徑。
2. 即時 SteamID 模式（demo 用、不納入評估）：用 `IPlayerService/GetOwnedGames` 抓公開遊戲庫，遊玩時數最高的幾款當作喜歡的遊戲。
3. 結果全部預先算好存成快取，簡報當天沒有網路也能 demo。

## 繳交規則提醒

- 論文用 ACL 模板 `\usepackage[preprint]{acl}`，**≤6 頁**（不含 references）。第一頁要有標題、Team ID、姓名學號，**標題下方一定要放 GitHub repo 連結，沒有的話報告直接 0 分**。
- Repo 要包含程式碼、資料集、README。GitHub 單一檔案上限 100MB，大檔放 Hugging Face dataset 再附連結；steamid 先加鹽 hash 再公開。
- 檔名必須完全符合 `HW3_<TeamID>.zip` / `_report.pdf` / `_presentation.pptx|pdf`，錯了扣 5 分。
- Related Work 至少 3 篇，**引用都必須真實可查**（捏造會被扣分）。候選：BPR（Rendle et al., 2009）、LightGCN（He et al., 2020）、KGAT（Wang et al., 2019）、SASRec（Kang & McAuley, 2018，使用 Steam 資料集）、Steam bundle 推薦（Pathak et al., 2017）、LLMRank（Hou et al., 2024）、TALLRec（Bao et al., 2023）。寫進論文前逐一確認出處。
- Contributions 只有使用者一人；要附 AI Usage Statement，說明哪些步驟用了 AI、哪些決策由使用者自己做並驗證。

## 程式結構

```
configs/crawl.yaml          Stage 1 參數（時間、每季上限、rate limit、pilot）
src/crawl/client.py         依序發送請求 + 固定間隔 + 指數退避（429/403/5xx）
src/crawl/steamspy.py       SteamSpy `all` 頁面（0-based，每頁分開快取）
src/crawl/appdetails.py     商店 appdetails（發售日 + KG 用的 metadata）
src/data/clean.py           Stage 2 清理規則
scripts/crawl_full.py       完整爬取：appdetails → 遊戲池 A/B → 評論（data/raw/reviews/）
scripts/clean.py            Stage 2 → data/processed/interactions.csv.gz + games.csv + clean_stats.json
scripts/crawl_coldstart.py  冷啟動遊戲 valid/test 期間的評論（不設上限）
scripts/crawl_counts.py     history 每季真實評論數（熱門度）
src/eval/questions.py       Stage 3 出題規則
scripts/build_questions.py  → data/processed/questions/*.jsonl
configs/eval.yaml           Stage 3 參數（seed、抽樣人數、negatives）
scripts/crawl_tags.py       SteamSpy tags → data/raw/steamspy_tags.jsonl
src/kg/wikidata.py          Wikidata SPARQL（P179/P136/P8345/P1434/P86/P57/P287）→ data/raw/wikidata.json
src/kg/build.py             KG schema 與正規化規則
scripts/build_kg.py         → data/processed/kg/
src/rec/kg_index.py         KG 查詢、IDF、兩步路徑
src/rec/prompts.py          B3 / B4 / KG 的 prompt、B4 長度對齊、B5 打分
src/rec/llm.py              vLLM 推論（structured output，id 範圍 = 候選數）
src/rec/rerank.py           兩階段：B5 前 20 名 → 3 種順序 → Borda
src/eval/metrics.py         HR@10、NDCG@10、MRR、bootstrap CI
scripts/run_llm.py          --set valid|test|coldstart --runs names kg:K text:K → data/processed/runs/
scripts/run_kg_overlap.py   B5
src/rec/kg_scorer.py        Ours：KG scorer（content + co_liked）、cold placement、history_weighter
src/rec/baselines.py        MostPop、BPR-MF、EASE
scripts/train_kg_scorer.py  co_liked 邊 + 權重（history 虛擬題）
scripts/run_baselines.py    MostPop / BPR / ItemKNN / KG scorer 與 ablation 的 runs
src/rec/hybrid.py           Ours-H 特徵
scripts/train_hybrid.py     Ours-H（LambdaRank）+ EASE runs；--write-runs
scripts/eval_full_catalogue.py  全遊戲排序檢查
scripts/report.py           → data/processed/report/tables.md
scripts/cases.py            案例 C1–C4 + 共同模式 → data/processed/report/cases.md
scripts/tag_sensitivity.py  拿掉 SteamSpy tag 的敏感度分析
scripts/build_cost.py       建置 / 推論成本 → data/processed/report/build_cost.md
scripts/make_manual_sheet.py / score_manual.py / record_label.py  人工檢查表（annotations/，有進版控）
scripts/prompt_example.py   §4/§5 的處理後例子、特徵列、prompt → report/examples.md
results/                    data/processed/report/ 的 md/json 複本（進版控；重跑報表後要再複製）
docs/HANDOFF.md             給寫論文 / 簡報組員的交接文件
scripts/release_data.py     公開資料集（加鹽 hash）→ data/release/（進版控）
src/crawl/reviews.py        評論爬蟲：新/舊兩種 backend、每季上限、可續跑（_state.jsonl）
src/analysis/pilot_stats.py pilot 統計：使用者重疊、各期間評論數、可用測試使用者數
scripts/pilot.py            pilot 主程式
tests/test_crawl_mock.py    離線 mock 測試（翻頁、上限、429、續跑、fallback）
docs/HW3_spec.pdf|txt       作業規格
```

慣例：從 repo 根目錄用 `python -m scripts.xxx` 執行；原始資料放 `data/raw/`（gitignored），處理後的資料放 `data/processed/`；所有隨機性都要固定 seed，並寫進 config。
