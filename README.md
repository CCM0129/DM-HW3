# DM-HW3：以內容知識圖譜做 Steam 遊戲推薦

陽明交大資料探勘 HW3。程式、資料和文件都在 [`steam-rec/steam-rec/`](steam-rec/steam-rec/)。

| 想看的內容 | 位置 |
|---|---|
| 總覽、結果、安裝、pipeline、資料說明 | [`steam-rec/steam-rec/README.md`](steam-rec/steam-rec/README.md) |
| 資料集（使用者 id 已加鹽 hash） | [`steam-rec/steam-rec/data/release/`](steam-rec/steam-rec/data/release/) |
| 結果報表 | [`steam-rec/steam-rec/results/`](steam-rec/steam-rec/results/) |
| 論文與簡報的交接文件 | [`steam-rec/steam-rec/docs/HANDOFF.md`](steam-rec/steam-rec/docs/HANDOFF.md) |

## 測試集結果（2,000 位使用者，2026 上半年）

- **主方法 Ours-H**：用 LightGBM LambdaRank 結合 KG 內容特徵與 CF 特徵。NDCG@10 為 0.323，BPR-MF 是 0.282，EASE 是 0.290。
- **新遊戲**：答案是訓練期間之後才上市的遊戲時，所有 CF baseline 的 HR@10 都是 0，Ours-H 是 0.406。
- **推薦理由**：盲測人工檢查（有根據 / 個人化）的結果如下：

  | LLM 寫理由時的輸入 | 有根據 | 個人化 |
  |---|---|---|
  | KG 路徑 | 72% | 100% |
  | metadata 文字 | 12% | 40% |
  | 只給遊戲名稱 | 34% | 64% |
