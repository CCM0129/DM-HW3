# CLAUDE.md — 專案交接文件（Steam 遊戲推薦系統，NYCU 資料探勘 HW3）

> 這份文件給 Claude Code 讀，記錄了到目前為止的所有設計決定與待辦事項。
> 作業規格全文：`docs/HW3_spec.pdf`（純文字版 `docs/HW3_spec.txt`，可直接 grep）。

## 與使用者的合作方式（重要）

- 使用者**獨立完成**這份作業（沒有組員），用一張 **RTX 4090（24GB）** 跑所有 LLM 實驗。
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

## 預定的切分（Stage 3 再正式確認）

- History：[2023-01-01, 2025-07-01)：建 KG、訓練 CF、計算熱門度都**只能**用這段
- Validation：[2025-07-01, 2026-01-01)：調 prompt、知識預算、超參數
- Test：[2026-01-01, 2026-07-01)：所有設計定案後**只跑一次**
- 測試題目：每位使用者在該期間的第一則好評當答案，加上 49 個沒互動過的遊戲作為 negative（固定 seed），組成 **1+49 候選集**。候選集存成檔案，所有方法共用。
- 指標：HR@10、NDCG@10、MRR，再加上 Coverage 和長尾佔比；mean ± std 或對使用者做 bootstrap 95% CI。
- Slices：新遊戲（冷啟動）、長尾、使用者歷史長短。

**Leakage 規則**（規格會扣分）：
- 測試期的互動、熱門度、評論都不能進入任何處理後的資料（KG、特徵、prompt）。
- 社群 tags 是現在的快照，可能包含測試期之後的資訊 → 要嘛只用發售時就有的欄位，要嘛在 Limitations 說明。這個 Stage 4 再決定。
- LLM 預訓練可能記得熱門遊戲 → 在 §6 討論；測試期在多數模型的訓練截止日之後是有利的論點。

## 目前進度

| 站 | 內容 | 狀態 |
|---|---|---|
| 1 | 資料蒐集 | **完成**（2026-12-04 06:15）：1,411 款（A 1,385 / B 26），347 萬則評論，51,256 個請求 0 次 429 |
| 2 | 清理與互動定義 | **完成**：`data/processed/{interactions.csv.gz, games.csv, clean_stats.json}` |
| 3 | 切分與測試題（時間切點、候選集、negative 抽樣方式） | 待討論 |
| 4 | KG 設計（schema、來源、leakage） | 待討論 |
| 5 | 模型輸入（路徑檢索、prompt、token 預算） | 待討論 |
| 6 | Baselines 實作 | 待討論 |
| 7 | 評估與分析（指標、bootstrap、slices、≥3 cases、成本、理由的 faithfulness） | 待討論 |
| 8 | UI（Streamlit） | 待討論 |
| 9 | 論文與簡報 | 待討論 |

## Pilot 結果（2026-12-03，100 款遊戲，請求間隔 0.5 秒）

- 3,693 個請求，0 次 429，每款遊戲約 23 秒 → 完整爬取（約 1,400 款）約 12 小時。新版 review API 匿名可用，不需要 API key。
- 220k 則評論、214k 位使用者；≥3 則的使用者 646 人（≥5 只有 47 → 確認用 ≥3）。子抽樣顯示 ≥3 則使用者數約隨遊戲數的 2.5 次方成長，完整遊戲池的可用測試使用者會遠多於 LLM 跑得完的量 → Stage 3 要抽樣測試使用者。

## Stage 2 決定（2026-12-03，使用者全部照建議）

1. `voted_up` = 喜歡。只有好評當預測答案；負評保留在使用者歷史中，prompt 裡標成「不喜歡」。
2. 剔除 `received_for_free` 和 `refunded` 的評論（pilot 中約 2.4%）。
3. 使用者資格：history 期間評論數 ≥2（好評負評都算），而且在 valid/test 期間有 ≥1 則好評（= 「≥3 則」；只看 history 計數，避免用到未來資訊）。
4. 不對遊戲做 k-core（互動少的遊戲正是冷啟動和長尾 slice）。只對使用者設門檻。
5. 不做遊玩時數過濾，只在報告中列出分布（完整資料：中位數 13.8 小時，p10 為 2.4 小時）。
6. **冷啟動用資料定義**（2026-12-04 使用者決定）：遊戲在清理後的 history 互動數 ≤ `slices.cold_start_max_history`（預設 0），**不看**商店發售日。熱門度、長尾也一律只用 history 計算。

## 清理後的數字（2026-12-04）

- 3,372,049 則評論（history 239 萬 / valid 49 萬 / test 49 萬），2,587,954 位使用者，好評率 86.9%；剔除 free 84,402 則、refunded 15,474 則。
- 符合資格的使用者：history ≥2 有 272,406 人；valid 27,751 人、test 23,005 人 → 遠多於 LLM 跑得完的量，Stage 3 要抽樣。
- 冷啟動（history = 0）只有 4 款：Silksong、FF Tactics Ivalice Chronicles、Mewgenics（只在 test 期有評論）、Captain Spirit（幾乎沒有評論）。第一個好評是冷啟動遊戲的測試題：valid 59 題、test 60 題 → **統計力不足，Stage 3 要決定怎麼處理**。
- 注意：每季上限 215 則，所以 `n_history` 是「爬到的數量」，最高約 2,150，不是真實熱門度。

**下一步**：討論第 3 站（切分與測試題、測試使用者抽樣人數、冷啟動 slice 題數不足怎麼辦）。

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
scripts/clean.py            Stage 2 → data/processed/interactions.csv.gz + clean_stats.json
src/crawl/reviews.py        評論爬蟲：新/舊兩種 backend、每季上限、可續跑（_state.jsonl）
src/analysis/pilot_stats.py pilot 統計：使用者重疊、各期間評論數、可用測試使用者數
scripts/pilot.py            pilot 主程式
tests/test_crawl_mock.py    離線 mock 測試（翻頁、上限、429、續跑、fallback）
docs/HW3_spec.pdf|txt       作業規格
```

慣例：從 repo 根目錄用 `python -m scripts.xxx` 執行；原始資料放 `data/raw/`（gitignored），處理後的資料放 `data/processed/`；所有隨機性都要固定 seed，並寫進 config。
