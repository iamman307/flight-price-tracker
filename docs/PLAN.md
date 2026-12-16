# 機票價格追蹤 flight-price-tracker：開發計畫 v1.1（2026-12-16）

放在 repo 的 `docs/PLAN.md`。標「待實測」的項目在驗證前不得當成事實寫進程式。

## 0. 決策摘要

| 項目 | 決定 | 狀態 |
|---|---|---|
| 第一條航線 | TPE ⇄ DAD（峴港），2027-05-13 去、05-18 回，只看直飛 | 使用者已定 |
| 航空公司 | 全部直飛航空都記錄，星宇（JX）獨立標示 | 使用者慣搭星宇 |
| 人數 | 同時查 1 人與 6 人 | Claude 建議 |
| 目標價 | 未定。先收資料，之後再設 | 使用者已定 |
| repo | `iamman307/flight-price-tracker`，先私有，PR3 要開 GitHub Pages 時再由使用者改成公開 | 使用者已定 |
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
- `data/usage.json` 記錄當月已用次數，月份以台灣時間計算，新的月份從 0 開始。
- 查詢前先確認本次最多請求數（查詢數 ×（1＋重試次數），目前 2 × 2 = 4）不會讓當月超過 230 次；會超過就不查詢、工作失敗並開 Issue，不得繼續打。
- 失敗最多重試 1 次，重試也計入用量。任一查詢失敗就停止，不再送後面的查詢。
- 台灣日期到出發日當天起，或設定檔標成 `purchased: true`，就不發請求並正常結束。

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

### 實測結論（2026-12-16，probe 加上使用者核對 Google Flights 網頁）

| # | 結論 |
|---|---|
| V1 | `price` 是來回總價。 |
| V2 | `adults=6` 的 `price` 是 6 人總價。`price_basis` 填 `total`（全部乘客的來回總價）。 |
| V3 | 回程直飛只驗證過 IT（台灣虎航）；其他航空的回程是否也限制為直飛尚未驗證。 |
| V4 | 去程直飛有 IT、BR、CI、JX 四家。 |
| V5 | `TWD` 與 `zh-TW` 正常。 |

每人價格：`price_per_person = price_raw ÷ adults`，四捨五入到整數（.5 進位）。

## 3. 資料格式

- `config/routes.yml`：航線、日期、人數、直飛、目標價（可空白）、`price_basis`、`purchased`。
- `data/observations.csv`：每次查詢、每個直飛去程航班一列。
  欄位：`ts,query_id,airline,flight_number,depart_at,arrive_at,price_raw,price_per_person,status,suspect`。`ts` 用 ISO 8601，+08:00。
  - `status`：`ok`，或 `no_nonstop`（查無直飛）。查無直飛也記一列，航班與價格欄留空，不寫 0、不沿用舊價。
  - `suspect`：`true`／`false`，見 §4。
  - `depart_at`、`arrive_at` 是 API 給的當地時間字串，照原樣保存。
- `data/latest.json`：最新一次成功查詢的狀態，給前端讀：`updated_at`（最後成功更新時間）、航線、`price_basis`，每個查詢的 `status`、直飛航班（依價格排序）、`cheapest`、`cheapest_jx`（星宇）。
- `data/insights.json`：API 提供的 `price_level`、`typical_price_range`、`price_history`（另存 `lowest_price`）。標明來源是 Google，與自己累積的紀錄分開畫。缺少 `price_insights` 不算失敗，該查詢記 `available: false`。
- `data/usage.json`：當月查詢次數（`month`、`count`、`limit`、`updated_at`）。
- 兩個查詢都成功才寫 `observations.csv`、`latest.json`、`insights.json`；任一失敗只更新 `usage.json`。

## 4. 防呆

- API 錯誤、回應格式不符：工作失敗，不寫價格資料，開或更新同一個 `fetch-broken` Issue；下一次查詢成功時自動關閉。
- 「查無直飛」是有效結果，要記錄，不能當成 0 元，也不能沿用舊價。
- 單次變動超過 40%（同一查詢、同一航班，與該航班上一次記錄的價格比；剛好 40% 不算）：照記並標 `suspect`，該次不通知，下一次仍成立才通知。
- 網站顯示最後成功更新時間，超過 36 小時就顯示警告。

## 5. 通知規則

由 `tracker/notify.py` 在 `fetch.yml` 查價之後、commit 之前執行（查價失敗也執行），用 ntfy 推播（T012）。

價格規則一律用 6 人查詢的每人價，`price_basis` 未確認時不發價格通知；已購票或到出發日的路線也不發價格通知：

1. **新低**：追蹤滿 7 天後，比「基準價」低 3% 以上。基準價一開始是前 7 天不是 `suspect` 的最低每人價（前 7 天沒有可用的點，就用之後第一個可用的點）；只有成功送出後才改成這次的價格並存進 `alert_state.json`。送出失敗或沒設定 `NTFY_TOPIC` 時基準價不變，下次仍成立就補送。基準價只降不升，所以連續小跌累積到 3% 也會通知，反彈後再跌回同價不會重複通知。訊息寫明是比「追蹤首週最低」還是「上次通知價」低多少。
2. **星宇降價**：追蹤滿 7 天後，星宇比過去 7 天中位數低 5% 以上。
3. **目標價**：`target_price`（每人價）有填才檢查，低於或等於就通知，不必等 7 天。

- 「這次的點」是最新一次查詢的最低價航班（星宇規則用最低價的星宇航班），和網站走勢圖一樣。
- 這次的點若為 `suspect` 就不通知，也不改基準價。計算首週最低與中位數時，排除這次的點和所有 `suspect` 的點，下一次價格仍成立時才能通知。
- 不重複通知（取代原本的「24 小時內不重複」）：新低見上面的基準價。星宇降價與目標價通知過後，要比上次通知價再低 3% 以上，或價格曾回到門檻以上（一個不是 `suspect` 的點不成立）後再次觸發，才再通知。
- 送出失敗不算通知過，下次執行補送；補送時價格已不成立就取消。
- **抓取中斷**：連續 2 次失敗（額度不足也算）通知一次，恢復後再通知一次。已購票或到出發日而停查不算失敗。

同次多項合併成一則：航空、航班、每人價、6 人總價、觸發原因與差距、提醒「查詢價不等於結帳價」，點擊開啟網站。
狀態存在 `data/alert_state.json`（不含主題，不部署到網站）。`NTFY_TOPIC`（必要）、`NTFY_SERVER`（選填，預設 ntfy.sh）只從環境變數讀取，主題放在 JSON 內容、不放網址，log 不出現主題、伺服器網址或回應內容；沒設定 `NTFY_TOPIC` 就略過，不算失敗。通知失敗不影響資料 commit，也不讓工作失敗。
`ntfy-test.yml` 只能手動執行，送一則測試通知；沒設定 `NTFY_TOPIC` 或送出失敗時工作失敗並說明原因。
3%、5%、7 天是初始假設，收集 2 到 3 週資料後再調整。

## 6. 手機畫面

網站在 `site/`（純 HTML/CSS/JS，不用 build，手機優先，繁體中文），由 `.github/workflows/pages.yml` 部署到 GitHub Pages，可加到手機主畫面（PWA）。頁面有 `robots noindex`，不放姓名或其他個資。

1. 首頁：最低每人價（航空、航班、時間）、星宇每人價、6 人總價、6 人查詢比 1 人查詢每人貴多少、最後更新時間（台灣時間）。
2. 走勢圖：「全部最低」與「星宇」兩條線，可切換 1 人／6 人，縱軸一律是每人來回價，資料來自 `observations.csv`。圖是自己畫的 SVG，不用圖表套件。
3. Google 歷史價格圖：只在該查詢有 `price_history` 時顯示，與走勢圖分開，註明「來源：Google，所有航空最低價，不是星宇」，標出最低、最高與日期。
4. 航班列表：航空、航班、去程起降時間、每人價、總價，依價格排序。時間是各機場的當地時間。
5. 固定提醒：「查詢價不等於結帳價；廉航行李、選位、刷卡手續費可能另計。回程航班未顯示。」
6. 走勢圖超過 60 個點時不畫一般圓點，只留 `suspect` 與最新一點；星宇維持虛線。
7. 特殊情況：查無直飛寫「查無直飛」、圖上斷線（不畫成 0、不沿用舊價）；沒有星宇寫「這次沒有星宇」；`suspect` 的點用紅圈標記；超過 36 小時沒更新顯示警告；只有一筆資料時圖照常顯示；`price_basis` 不是 `total` 或 `per_person` 時顯示「價格口徑未確認」、不換算每人價。
8. 資料先從網路抓，失敗或 4 秒沒回應才用 service worker 的快取，並標示為離線資料。外部文字一律用 `textContent` 寫入。
9. 部署只放 `site/` 與 `data/` 的 `latest.json`、`insights.json`、`observations.csv`，`usage.json`、`alert_state.json` 不公開。部署失敗時等 30 秒重試一次。

## 7. 沿用 pc-price-tracker

- 直接參考：ntfy 推播與測試按鈕、GitHub Issue 通知、PWA（manifest、service worker、圖示腳本）、Pages 部署、版本與 CHANGELOG 規則。
- 不沿用：原價屋解析、品項比對、配單、行情指數。
- 新 repo 的 secrets 要重新設定。`NTFY_TOPIC` 可以填同一個主題，手機不用重新訂閱。

## 8. PR 切分（stacked）

| PR | 任務 | 內容 | 版本 | 過關條件 |
|---|---|---|---|---|
| 1 | T009 | 骨架、API client、手動執行的 `probe` workflow | 0.1.0 | 使用者能在手機按下 probe 並看到價格摘要（已完成） |
| 2 | T010 | 依實測結果寫 parser、每日排程、寫入 data、額度與防呆（原 PR2、PR3 合併） | 0.2.0 | 連續 3 天正常更新 |
| 3 | T011 | 網站與走勢圖、Pages、PWA（合併後使用者把 repo 改成公開） | 0.3.0 | 手機能安裝並開啟 |
| 4 | T012 | ntfy 降價推播與測試按鈕、Pages 部署重試、圖例與走勢圖外觀修正 | 0.4.0 | 手機收到測試通知 |

每個 PR 經 Claude 審核、使用者合併後，才建立下一張任務單。

## 9. 分工

| 誰 | 做什麼 |
|---|---|
| 使用者 | 建 repo、申請 SerpApi 並設定 secrets、按 probe、最後合併 |
| Claude | 寫規格與任務草稿、審 PR、把結果寫進「審核」分頁 |
| Duet | 依任務單開分支、寫程式、開 PR；不合併、不碰 secrets |

## 10. 風險

- **隱私**：repo 在 PR3 改成公開後，出國日期、人數與先前全部 commit 都會公開。不寫姓名、住址、訂位代號。購票後可停止追蹤，但 git 歷史仍然看得到。
- **來源**：SerpApi 是擷取 Google Flights 結果的第三方服務，額度、格式或服務都可能改變。client 與 parser 分開，方便替換。
- **6 人票價**：便宜艙位不足 6 席時，6 人查詢可能比 1 人查詢貴。分開訂也許較便宜，但航班異動時不會一起處理。
- **排程**：GitHub cron 可能延遲，不適合抓限時快閃價。
- **官網促銷碼**：航空公司官網的折扣碼或會員價不一定會出現在查詢結果，下單前要再看官網。
