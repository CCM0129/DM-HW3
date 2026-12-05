# 交接文件：論文與簡報

> 給接手寫論文和做投影片的組員。實驗全部做完了，這份文件說明每一節要寫什麼、數字從哪個檔案拿、哪些事情一定要照實揭露。
> 作業規格：E3 上的 HW3 規格投影片。專案總覽：[`../README.md`](../README.md)。

## 0. 繳交前必做（任何一項沒做都會扣分或 0 分）

| 事項 | 規則 | 狀態 |
|---|---|---|
| Team ID、所有組員姓名學號 | 論文第一頁 | 待填 |
| **GitHub 連結放在論文第一頁、標題下方** | 沒放 → 報告 **0 分** | 待做 |
| repo 改成 public | 助教要看得到 | **完成**（2026-12-05 已公開：https://github.com/CCM0129/DM-HW3） |
| 資料集公開 | 「code, datasets and a short README」；steamid 要先加鹽 hash | **完成**：`data/release/`（說明見該資料夾 README）；repo 公開後就算公開 |
| 檔名 | `HW3_<TeamID>.zip`，內含 `HW3_<TeamID>_report.pdf`、`HW3_<TeamID>_presentation.pptx` 或 `.pdf`；錯了扣 5 分 | 待做 |
| 論文 | ACL 模板 `\usepackage[preprint]{acl}`，正文 ≤ 6 頁（不含 references），不能改邊界和字級 | 待寫 |
| 摘要 | ≤ 150 字 | 待寫 |
| 期限 | 2026-12-14（一）23:59 上傳 E3，不收遲交；12-15（二）課堂報告，**嚴格 8 分鐘** | |

## 1. 一段話講完這份作業

- **應用：** Steam 遊戲推薦。
- **使用者：** 有寫評論的 Steam 玩家，要決定下一款買什麼。
- **輸入與輸出：** 輸入使用者過去評論過的遊戲（喜歡 / 不喜歡）。從 50 個候選（1 個隱藏答案 + 49 個隨機負例）排出前 10 名，每款附一句理由。
- **研究問題：** 把商店 metadata 做成知識圖譜（KG），能不能讓推薦更準？特別是 **新遊戲（冷啟動）**，以及理由是否 **更忠實、更個人化**。
- **主方法 Ours-H：**
  1. LightGBM LambdaRank 把 KG 內容特徵和 CF 特徵合在一起排序。KG 內容特徵是和使用者喜歡的遊戲共有的開發商、系列、類型、tag 等，依 IDF 加權。CF 特徵包括 co-like、ItemKNN、EASE、BPR。
  2. 沒有任何互動的新遊戲，依 KG 內容分數放進排序（cold placement）。
  3. 最後由 LLM（Qwen3-8B-FP8，temperature 0）依 KG 路徑為每款遊戲寫理由。

**三個貢獻（每個都要在 §7–§8 有數字支持）：**
1. 一份 Steam 內容 KG：1,411 款遊戲、30,101 條三元組、10 種關係，來源是 Steam store、SteamSpy 和 Wikidata。另外收集了一份依時間切分的評論資料：337 萬則評論、2023-01 到 2026-06。
2. KG + CF 混合排序（Ours-H），在 test 上贏過所有 CF baseline，並能推薦 CF 完全推不出來的新遊戲。
3. 在相同推薦清單下比較三種 LLM 理由輸入：KG 路徑、metadata 文字、只給名稱。KG 路徑的理由最有根據、最個人化，自動評估、LLM judge、人工檢查三種方法結論一致。

## 2. 名詞對照（程式 / 結果檔的名稱 → 論文用的名稱）

| 結果檔裡的名稱 | 論文名稱 | 說明 |
|---|---|---|
| `hybrid` | **Ours-H** | 主方法 |
| `hybrid_cf_only` | Ours-H w/o KG | 消融：拿掉 KG 特徵 |
| `hybrid_ctx` | Ours-H（修正前） | 要揭露，見 §5 |
| `kgscore` | KG scorer | Ours-H 的冷啟動 fallback，也是消融 |
| `kgscore_content` / `kgscore_coliked` | KG scorer 只用內容 / 只用 co-like | 消融 |
| `kgscore_nocold` | KG scorer 修正前 | 要揭露 |
| `mostpop` / `bpr` / `itemknn` / `ease` | B1 MostPop / B2 BPR-MF / B2b ItemKNN / B2c EASE | CF baselines |
| `kg_overlap` | B5 KG-overlap | 不用學習，只做 IDF 加總 |
| `rr20x3_names` / `rr20x3_texta_k3` / `rr20x3_kga_k3` | B3 LLM names / B4 LLM metadata text / LLM KG paths | 實驗 2：LLM 重排 B5 前 20 名 |
| `valid` / `coldstart_valid` / `test` / `coldstart` | 驗證集 / 冷啟動驗證集 / 測試集 / 冷啟動測試集 | |

## 3. 論文各節：寫什麼、數字在哪

各節配分來自規格。以下所有路徑都相對於 `steam-rec/steam-rec/`。

### Abstract & §1 Introduction（7 分）
- **動機：** Steam 一年上架上萬款遊戲。新遊戲剛上市時沒有互動資料，CF 推不出來，但玩家最想知道的往往就是新遊戲。另外，推薦理由要能被驗證。
- **研究問題、貢獻：** 見上面第 1 節。
- **摘要要放的數字：**
  - test NDCG@10：Ours-H 0.323，BPR 0.282，EASE 0.290。
  - 冷啟動 HR@10：Ours-H 0.406，所有 CF 方法都是 0。
  - 理由人工檢查（有根據 / 個人化）：KG 路徑 0.72 / 1.00，metadata 文字 0.12 / 0.40，只給名稱 0.34 / 0.64。

### §2 Related Work（6 分）
- 至少 3 篇，建議做成一張比較表（工作 / 用的資料 / 模型 / 和本作的關係）。
- 候選文獻：

  | 文獻 | 和本作的關係 |
  |---|---|
  | BPR（Rendle et al., UAI 2009） | B2 baseline |
  | EASE（Steck, WWW 2019） | B2c baseline |
  | KGAT（Wang et al., KDD 2019） | 把 KG 放進推薦 |
  | LambdaMART / LightGBM（Burges 2010 tech report; Ke et al., NeurIPS 2017） | Ours-H 的排序模型 |
  | SASRec（Kang & McAuley, ICDM 2018） | 使用 Steam 資料集 |
  | LLMRank（Hou et al., ECIR 2024） | LLM 當排序器，也發現位置偏誤 |
  | TALLRec（Bao et al., RecSys 2023） | LLM 推薦 |
  | Krichene & Rendle（KDD 2020） | 抽樣評估不可靠，所以本作另外做了全遊戲排序 |

- **規格明說捏造文獻會扣分**：每一篇都要自己去 ACL Anthology、DBLP 或出版社頁面確認作者、年份、會議後再放進 BibTeX。上面的年份和會議都要再查一次。

### §3 Task Definition & Data（12 分）
**任務卡：**

| 欄位 | 定義 |
|---|---|
| 使用者 | history 期間至少 2 則評論、且 valid/test 期間至少 1 則好評的評論者 |
| 項目 | 1,411 款 Steam 遊戲（SteamSpy 評論數 ≥ 200） |
| 正例 | `voted_up` = 喜歡；負評留在歷史裡標成「不喜歡」 |
| 輸入 → 輸出 | 歷史 → 50 個候選排前 10 名 + 理由 |
| 測試題 | 每位使用者在該期間第一則好評當答案，加 49 個負例（使用者從沒評論過、答案日期前已發售的遊戲，均勻抽樣，seed 42） |

**統計表**（`data/release/processed/clean_stats.json`）：

| 項目 | 數字 |
|---|---|
| 評論 | 原始 3,471,925 則；剔除免費取得 84,402、退款 15,474；清理後 3,372,049 則 |
| 使用者 | 2,587,954 人 |
| 好評率 | 86.9% |
| 各期間評論 | history 2,385,282 / valid 494,905 / test 491,862 |
| 遊玩時數中位數 | 13.8 小時 |

**清理理由：**
- 免費取得和退款的評論不代表真實偏好，所以剔除。
- 不對遊戲做 k-core，因為冷門遊戲正好是長尾和冷啟動要研究的對象。

**資料特性：**
- 冷啟動遊戲只有 3 款：Silksong、Mewgenics、FFT Ivalice Chronicles。
- 長尾：test 答案中 1,747 / 2,000 落在熱門度後 80% 的遊戲。slice 數字在 `results/tables.md`。

**題目數：** valid 500、test 2,000、冷啟動 test 2,000、冷啟動 valid 500。冷啟動題目的答案：Mewgenics 1,431、Silksong 510、FFT 59。

### §4 Data Processing（12 分）

**4.1 主方法**

- **KG 的 10 種關係：**

  | 關係 | 來源 |
  |---|---|
  | developed_by、published_by、has_genre、has_mode | Steam store |
  | has_tag（取票數前 10） | SteamSpy |
  | in_series、in_franchise、has_fine_genre、composed_by、created_by | Wikidata |

  設計理由：只放內容資訊，不放由互動算出的邊（co-like 另外作為 CF 訊號）；公司和人物共用同一種節點，讓同一位創作者能連起不同遊戲；tag 取票數前 10、跳過和 Steam genre 重複的；has_mode 只保留玩法相關的模式（單人、co-op、PvP 等），成就、雲端存檔這類丟掉。
- **co_liked_with 邊：** 只用 history 期間的好評算 item cosine，至少要有 5 位使用者同時喜歡兩款遊戲。
- **實際處理後的例子：**
  - Mewgenics 的全部三元組：`results/examples.md` 第 1 節。
  - 其他遊戲：`data/processed/kg/example.md`。
  - 各關係的覆蓋率：`data/processed/kg/kg_stats.json`。
- **Ours-H 的特徵：** 23 個，一位使用者 × 一個候選遊戲一列。實際數值見 `results/examples.md` 第 2 節。
- **訓練資料：** 用 history 期間內部再切出的 23,699 道虛擬題訓練。這些題目的 profile 早於 2025-01-01，答案落在 2025 上半年，所以不碰 valid/test。

**4.2 baselines 的處理**
- BPR、EASE、ItemKNN：只用 history 好評矩陣。
- MostPop：用 history 期間的真實評論數。
- LLM 方法的 metadata 文字和 KG 用的是**完全相同的三元組**，只是平鋪成文字。長度和 KG prompt 對齊在 ±500 tokens 以內（99% 以上符合）。

### §5 Method（13 分）

**Pipeline 圖必畫**（規格要求），分兩部分：
- **事前建好：** 爬取 → 清理 → 建 KG + co_liked → 訓練 BPR / EASE → 用虛擬題訓練 Ours-H。
- **每次推薦時：** 使用者歷史 + 50 個候選 → 算特徵 → LightGBM 打分 → 冷啟動遊戲用 cold placement 放入 → 前 10 名 → 取每款的前 3 條 KG 路徑 → LLM 寫理由。

**Model input 範例：** `results/examples.md` 第 2、3 節，有特徵列、完整 prompt 和 JSON 輸出。輸出用 `id` 對回 appid。

**Cold placement：** 冷啟動遊戲的內容分數在這一題候選中排第 p 百分位，就給它暖遊戲分數的第 p 分位數。沒有參數，暖遊戲之間的順序不變。

### §6 Experimental Setup（10 分）
- **時間切分：** history [2023-01, 2025-07)，valid 2025 H2，test 2026 H1。KG、CF、熱門度、使用者 profile 都只用 history。
- **調參：**
  - 所有設計都只在 valid 上選：BPR grid 三輪、co_liked 權重 64、EASE λ = 3000、Ours-H 的葉子數與特徵組合、LLM 的 K。
  - test 只跑一次；例外見 §5 的揭露。
- **指標：**
  - HR@10、NDCG@10、MRR，附 bootstrap 95% CI。
  - 方法間比較用配對 bootstrap 的 ΔNDCG@10。
  - Coverage 和長尾佔比。
  - **熱門度加權指標**：每季只爬 215 則評論，答案分布被拉平；用真實評論數重新加權，test 的有效樣本數是 396。
- **LLM 記憶（規格要求討論）：**
  - Qwen3 在 2025 年發布，test 期間是 2026 H1，在它的訓練資料之後。
  - 但 Silksong 從 2019 年就很有名：names-only 在 Silksong 的 HR@10 是 0.575，在 Mewgenics 只有 0.194（`results/tables.md` 冷啟動分遊戲表）。這表示 LLM 對「有名的新遊戲」靠記憶在推。這是很好的討論素材。
- **Baselines 為什麼合適：**

  | Baseline | 回答的問題 |
  |---|---|
  | MostPop | 不做個人化的下限 |
  | BPR / EASE / ItemKNN | 不用 KG、純 CF 能做到多好（EASE 是很強的線性 CF） |
  | B5 | KG 不學權重，只做加總，能做到多好 |
  | Ours-H w/o KG | 同一個模型拿掉 KG，KG 本身的貢獻 |
  | LLM names / text / KG | 同一個 LLM、只改知識輸入，比較處理方式本身 |

- **Seed 與 LLM 設定：** seed 固定 42，LLM temperature 0。

### §7 Results（18 分）

**主表：**
- 來源是 `results/tables.md` 的 test 和 coldstart 表。README 有精簡版。
- 每欄最好的數字要用粗體。

**贏了嗎（CI 不含 0 才能說贏）：**

| 比較 | ΔNDCG@10 [95% CI] |
|---|---|
| Ours-H − BPR | +0.040 [0.028, 0.052] |
| Ours-H − EASE | +0.033 [0.024, 0.042] |
| Ours-H − KG scorer | +0.037 |
| Ours-H − Ours-H w/o KG | +0.015 [0.008, 0.022] |

- 全遊戲排序（`results/full_catalogue.md`）：贏 BPR（ΔNDCG@20 +0.010 [0.005, 0.014]），**和 EASE 打平**（+0.003 [−0.000, 0.006]）。要照實寫。

**在哪裡贏、在哪裡輸（slices，`results/tables.md`）：**

| Slice | HR@10 |
|---|---|
| 長尾答案 | Ours-H 0.589，BPR 0.529 |
| 熱門答案 | MostPop 0.858 最好；LLM names 0.447；Ours-H 0.348 |
| 冷啟動 | CF 全部是 0；Ours-H 0.406；**LLM metadata 文字 0.473 最好** |

**為什麼（R 編號，每個都要對到 §8.2 的案例）：**
- **R1** 沒有 co-like 證據時，KG 內容關係補上連結 → KG 特徵幫上 Ours-H。對應 C1。
- **R2** 目標和使用者只共有很泛的特徵時，KG 會把共有特定 tag 的錯誤遊戲排上來 → KG 也會害到。對應 C2。
- **R3** 新遊戲沒有互動，只有內容關係能把它連到使用者。對應 C3。
- **R4** LLM 讀 metadata 文字，能用到 KG 路徑以外的描述 → 在冷啟動上比 Ours-H 好。對應 C4。

**實驗 2（LLM 重排）：**
- 同一份 B5 前 20 名之下，KG 路徑 prompt（0.367）輸給 metadata 文字（0.424），也輸給只給名稱（0.392）。
- 這是負面結果，要照實寫。它也是「KG 直接拿來打分，比放進 prompt 給 8B LLM 讀更有效」的證據。
- 為什麼是兩階段：單階段（LLM 直接從 50 個候選挑 10 個）在 valid 上 HR@10 只有 names 0.268、text 0.344、KG 0.300，都輸給 B5 的 0.424；而且有明顯位置偏誤（KG 版答案在候選 #1–10 時 HR 0.15，在 #11–20 時 0.41）。所以改成 B5 先挑 20 個、LLM 用 3 種隨機順序重排再以 Borda 合併。

### §8 Analysis（14 分）

**8.1 成本**（`results/build_cost.md`）：

| 項目 | 成本 |
|---|---|
| KG 建置 | 0.37 秒 |
| co_liked 邊 | 1.8 秒 |
| EASE | 2.8 秒 |
| BPR | 150 秒 |
| Ours-H 訓練 | 特徵 3.7 秒 + 訓練 3.1 秒 |
| 推論 | 0.38 ms / 使用者 |
| LLM 理由 | 0.23 秒 / 使用者，716 + 333 tokens（KG prompt） |
| LLM 重排 | 每位使用者 3 次呼叫，約 1.2 秒、1,730 tokens / 次（`results/tables.md` 最後一張表） |
| 資料蒐集 | 約 12 小時（一次性） |

**8.1 理由忠實度：**
- **人工檢查：** 50 題盲測，每題 3 個理由，結果如下（原始標記檔不在 repo 中）。

  | 理由輸入 | 有根據 | 個人化 | 兩者都是 |
  |---|---|---|---|
  | KG 路徑 | 0.72 [0.58, 0.84] | 1.00 | 0.72 |
  | metadata 文字 | 0.12 [0.04, 0.22] | 0.40 [0.26, 0.54] | 0.08 |
  | 只給名稱 | 0.34 [0.22, 0.48] | 0.64 [0.50, 0.76] | 0.26 |

  KG − 文字：有根據 +0.60 [0.42, 0.74]，個人化 +0.60 [0.46, 0.74]。
- **自動 grounding 與 LLM judge**（`data/release/processed/explain/test_eval.json`）：

  | 理由輸入 | 提到的實體屬於該遊戲 | 實體是遊戲與使用者共有 | judge 個人化 |
  |---|---|---|---|
  | KG 路徑 | 0.646 | 0.541 | 3.56 |
  | metadata 文字 | 0.568 | 0.241 | 2.81 |
  | 只給名稱 | 0.489 | 0.235 | 3.57 |

  judge 是同一個 Qwen3-8B，而且有位置偏誤（A/B/C 平均 2.93 / 3.27 / 3.74），只能當輔助證據。
- **人工檢查一定要寫清楚的限制：**
  1. 「有根據」是對照 KG 結構化資料判斷。metadata 文字版讀的是商店描述，它寫的 storytelling、survival 這類詞可能確實出自描述，只是表上找不到。所以這個標準對文字版比較嚴。
  2. 只有一位標記者，是組員本人。標記時看不到 A/B/C 各是哪個系統（盲測），但沒有第二人可以算一致性。
  3. 常見錯誤型態：連到使用者的部分是對的，但模型自己補上資料裡沒有的類型詞，例如 survival、gothic horror、storytelling。
- **值得給使用者的建議：** Ours-H 幾乎沒有成本、準確度最高；理由用 KG 路徑，可以被驗證。如果只在意冷啟動準確度，讀 metadata 文字的 LLM 比較好，但它的理由大多沒根據。

**8.2 案例**（`results/cases.md`，已經依規格列出所有方法的名次）：

| 案例 | 題目 | 類型 | 名次 / 說明 |
|---|---|---|---|
| C1 | test-00392 Dragon Age: The Veilguard | KG 幫上忙（R1） | Ours-H 3、w/o KG 16、BPR 39 |
| C2 | test-00134 MechWarrior 5 | KG 害到（R2） | Ours-H 11、w/o KG 2；錯的第一名 American Truck Simulator 只因共有 Economy、Relaxing tag |
| C3 | coldstart-00011 Mewgenics | 冷啟動（R3） | CF 全部 48–50 名，Ours-H 第 1；metadata 文字版理由誤稱 Mewgenics 和 The Last Spell 同開發商（幻覺例子） |
| C4 | coldstart-00035 Mewgenics | 冷啟動輸給 LLM text（R4） | LLM text 3、Ours-H 18 |

**共同模式**（2,000 題 test，Ours-H 對 w/o KG）：
- KG 幫上忙 119 題、害到 89 題。
- 幫上忙的題目中，73% 的答案和使用者喜歡的遊戲沒有 co-like 連結（兩者都中的題目只有 24%）。
- 害到的題目中，答案最好的路徑 IDF 平均 2.02；幫上忙的題目是 3.12。
- **第一個改進方向：** 路徑分數加 IDF 門檻，或只在缺 CF 證據時才用 KG。

### §9 Conclusion & Limitations（5 分）
**結論：** 回答研究問題，不要放新的結果。
- KG 在一般遊戲上有小幅但顯著的幫助（+0.015），主要的贏面來自把多種 CF 訊號用排序模型組合起來。
- 冷啟動上，KG 是 CF 唯一的替代方案。
- 理由方面，KG 路徑明顯更可驗證、更個人化。

**限制（都要寫）：**
1. SteamSpy tag 是現在的快照，含 test 期間的投票。拿掉全部 tag 後（`results/tag_sensitivity.md`）：
   - Ours-H 仍贏 BPR（+0.030）和 EASE（+0.022）；
   - 但 KG 相對 w/o KG 的增量降到 +0.004，不顯著，也就是增量主要來自 tag；
   - 冷啟動方向因遊戲而異：Silksong 下降，Mewgenics 上升。
2. 冷啟動結果幾乎只由 2 款遊戲決定（Mewgenics、Silksong），要分遊戲報告。
3. 遊戲池用 SteamSpy 的累計評論數挑選，有輕微的未來資訊。
4. 每季只爬 215 則評論，答案分布被拉平，所以另外報告熱門度加權指標。
5. 1+49 抽樣評估可能高估差距，所以另外做了全遊戲排序（和 EASE 打平）。
6. LLM 記憶問題（Silksong，見 §6）。只用一個 8B 模型；prompt 敏感度沒有系統性測試。
7. 人工檢查只有一位標記者（見 §8.1）。

**下一個實驗：** IDF 門檻；把 LLM 換成更大的模型；第二位標記者。

### Contributions（3 分，放在 references 前面，算進 6 頁）
- **每位組員一條：** 寫具體做了什麼、負責哪幾節或哪幾張圖。實驗、資料、程式、人工標記由誰做，請和負責實驗的組員確認。
- **程式組分工：**

  | 組員 | 負責內容 |
  |---|---|
  | 鄭豈名 | baselines 與 KG scorer、主方法 Ours-H、推薦理由實驗 |
  | 鄭子翎 | 資料蒐集、清理與出題 |
  | 江首滬 | 知識圖譜建構、LLM 排序實驗 |
  | 吳藝葦 | 結果分析、理由人工檢查 |
- **AI Usage Statement 要寫的事實：**
  - 程式撰寫、實驗執行、結果整理使用了 Claude Code（Anthropic Claude Opus 5.5）。
  - 推薦理由的生成和 LLM judge 使用 Qwen3-8B-FP8，這是方法本身的一部分。
  - 每一站的設計決定（資料範圍、切分、KG schema、baseline、主方法、修正與揭露）都由組員討論後拍板。
  - 人工檢查的 150 個標記由組員親自完成。
  - 所有數字都由程式產生，可以重現。

## 4. 一定要揭露的事（不寫會被認為在 test 上調參）

1. **KG scorer 的 cold placement** 是第一次跑 test 後發現 bug 才加的：冷啟動遊戲的分數尺度太小，全部被排在最後。修正方法沒有參數，並另外建了 `coldstart_valid` 驗證；修正前的版本保留為 `kgscore_nocold`。
2. **Ours-H 修正：** valid 原本選到加了熱門度和發售天數特徵、冷啟動用原始分數的版本。兩個 valid 端檢查顯示它在鑽評估設計的漏洞：熱門度加權 HR@10 是 0.442 對 0.565；全遊戲冷啟動 HR@20 是 0.044 對 0.096。改版時這個版本的 test 已經跑過了，修正前的結果保留為 `hybrid_ctx`。它的 test 分數比較高（0.574），但不能拿來當主結果。
3. **Tag 快照**，見第 3 節的限制 1。
4. **遊戲池挑選用累計評論數**，見第 3 節的限制 3。

## 5. 投影片（8 分鐘、10 段，照規格 p.20 的順序）

| # | 內容 | 素材 |
|---|---|---|
| 1 | 標題、組員 | |
| 2 | 動機：新遊戲推不出來、理由要可驗證 | 冷啟動 CF = 0 的數字 |
| 3 | 任務定義 | 第 3 節的任務卡 |
| 4 | 相關研究 | 比較表 |
| 5 | 資料處理 | Mewgenics 的 KG 三元組（`results/examples.md`） |
| 6 | 方法 | pipeline 圖 + 一段 prompt |
| 7 | 實驗設定 | 時間軸圖 + baseline 表 |
| 8 | 結果 | 主表精簡版 + 冷啟動 + 理由人工檢查 |
| 9 | 分析 | C1 / C3 案例 + 成本 |
| 10 | 結論與分工 | 給使用者的建議 |

**Demo（選做）：** 原本規劃了 Streamlit UI，但沒有做。

## 6. 檔案導覽

| 想找的東西 | 位置 |
|---|---|
| 所有主表、slice、coverage、LLM 成本 | `results/tables.md`（機器可讀版 `results/results.json`） |
| 全遊戲排序 | `results/full_catalogue.md` |
| 拿掉 tag 的敏感度分析 | `results/tag_sensitivity.md` |
| 案例 C1–C4、共同模式 | `results/cases.md` |
| 建置與推論成本 | `results/build_cost.md` |
| 處理後的例子、特徵列、prompt + 輸出 | `results/examples.md` |
| KG 例子、各關係覆蓋率 | `data/processed/kg/example.md`、`kg_stats.json` |
| 每個步驟怎麼重跑 | `README.md` 的 Pipeline |

公開資料集在 `data/release/`：互動、所有題目、每個方法的排名、所有 LLM 理由、遊戲 metadata，使用者 id 都已加鹽 hash。還原方式見 `data/release/README.md`。原始評論內文和真實 steamid 不公開。
