# 機票價格追蹤 flight-price-tracker：開發計畫 v1（2026-12-16）

放在 repo 的 `docs/PLAN.md`。標「待實測」的項目在驗證前不得當成事實寫進程式。

## 0. 決策摘要

| 項目 | 決定 | 狀態 |
|---|---|---|
| 第一條航線 | TPE ⇄ DAD（峴港），2027-05-13 去、05-18 回，只看直飛 | 使用者已定 |
| 航空公司 | 全部直飛航空都記錄，星宇（JX）獨立標示 | 使用者慣搭星宇 |
| 人數 | 同時查 1 人與 6 人 | Claude 建議 |
| 目標價 | 未定。先收資料，之後再設 | 使用者已定 |
| repo | `iamman307/flight-price-tracker`，先私有，PR4 要開 GitHub Pages 時再由使用者改成公開 | 使用者已定 |
| 通知 | ntfy，沿用 pc-price-tracker 的做法 | 使用者已定 |
| 資料來源 | SerpApi 的 Google Flights API，免費方案每月 250 次 | Claude 建議 |
| 手機 App | PWA（GitHub Pages，加到主畫面），不做 APK | Claude 建議 |

## 1. 查詢與額度

每天 2 次，台灣約 08:43 與 20:43（UTC `43 0,12 * * *`），每次 2 個查詢：

| query_id | 內容 | 用途 |
|---|---|---|
| `dad-202705-1p` | 1 位成人 | 看市場最低價 |
| `dad-202705-6p` | 6 位成人 | 看 6 人一起訂的實際價格 |

- 用量：2 查詢 × 2 次 × 31 天 = **124 次/月**，剩 126 次給測試與第二條航線。
- 星宇不另外查，從同一份結果篩 JX，不多花額度。
- `data/usage.json` 記錄當月已用次數。達 230 次就停止查詢並開 Issue，不得繼續打。
- 失敗最多重試 1 次，重試也計入用量。
- 出發日過後，或設定檔標成 `purchased: true`，就自動停查。

請求參數：`engine=google_flights`、`departure_id=TPE`、`arrival_id=DAD`、`outbound_date`、`return_date`、
`type=1`（來回）、`stops=1`（只看直飛）、`adults`、`currency=TWD`、`hl=zh-TW`、`gl=tw`。

## 2. 待實測（做通知之前一定要先確認）

| # | 問題 | 驗證方式 |
|---|---|---|
| V1 | 來回查詢第一次回應的 `price`，是來回總價還是單程價？ | 同一時間與 Google Flights 網頁比對 |
| V2 | `adults=6` 的 `price`，是 6 人總價還是每人價？ | 比較 1 人與 6 人的數值，再與網頁比對 |
| V3 | `stops=1` 是否同時限制回程直飛？ | 用 `departure_token` 查一次回程，檢查航段數 |
| V4 | 2027-05-13 去、05-18 回是否都有直飛？有哪些航空？ | 看 probe 結果 |
| V5 | `TWD`、`zh-TW` 是否正常？ | 看 probe 結果 |

結論寫進 `config/routes.yml` 的 `price_basis`（`total` 或 `per_person`）。
`price_basis` 未設定時，網站顯示「價格口徑未確認」，並且**不發任何價格通知**。

## 3. 資料格式

- `config/routes.yml`：航線、日期、人數、直飛、目標價（可空白）、`price_basis`、`purchased`。
- `data/observations.csv`：每次查詢、每個直飛去程航班一列。
  欄位：`ts,query_id,airline,flight_number,depart_at,arrive_at,price_raw,price_per_person`。`ts` 用 ISO 8601，+08:00。
- `data/latest.json`：最新狀態，給前端讀。
- `data/insights.json`：API 提供的 `price_level`、`typical_price_range`、`price_history`。標明來源是 Google，與自己累積的紀錄分開畫。
- `data/usage.json`：當月查詢次數。

## 4. 防呆

- API 錯誤、回應格式不符：工作失敗，不寫價格資料，開或更新 `fetch-broken` Issue。
- 「查無直飛」是有效結果，要記錄，不能當成 0 元，也不能沿用舊價。
- 單次變動超過 40%：照記並標 `suspect`，該次不通知，下一次仍成立才通知。
- 網站顯示最後成功更新時間，超過 36 小時就顯示警告。

## 5. 通知規則（目標價未定時）

符合任一項就發 ntfy，同次合併成一則，同一規則 24 小時內不重複：

1. **新低**：追蹤滿 7 天後，每人價格比先前最低再低 3% 以上。
2. **星宇降價**：星宇每人價格比過去 7 天中位數低 5% 以上。
3. **目標價**：設定後，6 人查詢的每人價格低於或等於目標價。
4. **抓取中斷**：連續 2 次失敗。

訊息內容：航空、航班、每人價格、6 人總價、與先前最低的差距、網站連結。
3%、5%、7 天是初始假設，收集 2 到 3 週資料後再調整。

## 6. 手機畫面

1. 首頁：最低每人價、星宇每人價、6 人總價、與 1 人查詢的差額、最後更新時間。
2. 走勢圖：全部最低與星宇兩條線，可切換 1 人／6 人。
3. 航班列表：航空、航班、時間、價格。
4. 固定提醒：「查詢價不等於結帳價；廉航行李、選位、刷卡手續費可能另計。」

## 7. 沿用 pc-price-tracker

- 直接參考：ntfy 推播與測試按鈕、GitHub Issue 通知、PWA（manifest、service worker、圖示腳本）、Pages 部署、版本與 CHANGELOG 規則。
- 不沿用：原價屋解析、品項比對、配單、行情指數。
- 新 repo 的 secrets 要重新設定。`NTFY_TOPIC` 可以填同一個主題，手機不用重新訂閱。

## 8. PR 切分（stacked）

| PR | 任務 | 內容 | 版本 | 過關條件 |
|---|---|---|---|---|
| 1 | T009 | 骨架、API client、手動執行的 `probe` workflow | 0.1.0 | 使用者能在手機按下 probe 並看到價格摘要 |
| 2 | 待建 | 依實測結果寫 parser、trimmed fixture、測試 | 0.2.0 | V1 到 V5 都有結論 |
| 3 | 待建 | 每日排程、寫入 data、額度與防呆 | 0.3.0 | 連續 3 天正常更新 |
| 4 | 待建 | 網站與走勢圖、Pages、PWA（使用者先把 repo 改成公開） | 0.4.0 | 手機能安裝並開啟 |
| 5 | 待建 | ntfy 通知與測試按鈕 | 0.5.0 | 手機收到測試通知 |

每個 PR 經 Claude 審核、使用者合併後，才建立下一張任務單。

## 9. 分工

| 誰 | 做什麼 |
|---|---|
| 使用者 | 建 repo、申請 SerpApi 並設定 secrets、按 probe、最後合併 |
| Claude | 寫規格與任務草稿、審 PR、把結果寫進「審核」分頁 |
| Duet | 依任務單開分支、寫程式、開 PR；不合併、不碰 secrets |

## 10. 風險

- **隱私**：repo 在 PR4 改成公開後，出國日期、人數與先前全部 commit 都會公開。不寫姓名、住址、訂位代號。購票後可停止追蹤，但 git 歷史仍然看得到。
- **來源**：SerpApi 是擷取 Google Flights 結果的第三方服務，額度、格式或服務都可能改變。client 與 parser 分開，方便替換。
- **6 人票價**：便宜艙位不足 6 席時，6 人查詢可能比 1 人查詢貴。分開訂也許較便宜，但航班異動時不會一起處理。
- **排程**：GitHub cron 可能延遲，不適合抓限時快閃價。
- **官網促銷碼**：航空公司官網的折扣碼或會員價不一定會出現在查詢結果，下單前要再看官網。
