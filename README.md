# flight-price-tracker

機票價格追蹤：GitHub Actions 定時用 SerpApi（Google Flights）查價，記錄走勢、降價時通知。
規格見 [`docs/PLAN.md`](docs/PLAN.md)，代理人規則見 [`AGENTS.md`](AGENTS.md)。

目前是 0.2.0（PLAN §8 的 PR2）：手動查價 `probe`，加上每日排程查價 `fetch` 與 `data/` 紀錄。網站（PR3）與通知（PR4）還沒做。

## 開發

需要 Python 3.12。

```sh
pip install -r requirements-dev.txt
pytest                      # 測試不連網、不呼叫 SerpApi
```

## 手動查價（probe）

用來回答 PLAN §2 的 V1–V5。每次最多 3 個請求、不重試，不寫入任何檔案：

1. 1 位成人的來回直飛查詢
2. 6 位成人的來回直飛查詢
3. 用 1 的結果中最便宜航班的 `departure_token` 查一次回程

執行方式：GitHub →「Actions」→「probe」→「Run workflow」（手機上也能按）。
結果在該次執行頁面的 Summary：去程航班表（查詢、航空、航班、去程時間、航段數、price 原始值）、
回程航段數與 price 原始值、`price_level`、`typical_price_range` 與實際請求次數。

- 需要先在 repo 的 Actions secrets 設定 `SERPAPI_KEY`。缺少時工作會失敗並提示。
- price 是 API 原始值，probe 不判斷它是單程或來回、總價或每人價，請對照 Google Flights 網頁確認後，
  把結論寫進 `config/routes.yml` 的 `price_basis`。
- 查無直飛不算錯誤（包含 API 回應「hasn't returned any results」的情況），會照實寫出並繼續查；
  其他 API 錯誤、逾時或格式不符會讓工作失敗。
- probe 用掉的次數不寫進 `data/usage.json`，但會算進 SerpApi 每月 250 次的免費額度。

## 每日排程查價（fetch）

`.github/workflows/fetch.yml` 每天跑 2 次（UTC `43 0,12 * * *`，台灣約 08:43、20:43，GitHub 排程可能延遲），
也可以手動按「Actions」→「fetch」→「Run workflow」（會用掉額度）。每次查 1 人與 6 人兩個查詢，結果寫進 `data/`：

| 檔案 | 內容 |
|---|---|
| `data/observations.csv` | 每次查詢、每個直飛去程航班一列。查無直飛也記一列（`status=no_nonstop`，價格留空）。變動超過 40% 標 `suspect=true` |
| `data/latest.json` | 最新一次成功查詢的狀態（給 PR3 的網站讀） |
| `data/insights.json` | Google 提供的價格資訊（`price_level`、`typical_price_range`、`price_history`），與自己的紀錄分開 |
| `data/usage.json` | 當月（台灣時間）已用請求次數，含重試 |

- 價格口徑：`price` 是全部乘客的來回總價（`config/routes.yml` 的 `price_basis: total`），
  每人價 = 總價 ÷ 人數，四捨五入到整數。
- 兩個查詢都成功才寫價格資料。任一失敗：價格資料不變、只更新 `usage.json`、工作失敗，並開啟或更新
  標籤 `fetch-broken` 的 Issue；下一次查詢成功時自動關閉。
- 額度：查詢前先確認本次最多 4 個請求不會讓當月超過 230 次，會超過就不查並開 Issue。
- 購票後把 `config/routes.yml` 的 `purchased` 改成 `true`，或台灣日期到出發日當天起，排程就不再發請求。
- 排程用到的 secret 只有 `SERPAPI_KEY`，只在查價那一步使用。

本機試跑（會呼叫 SerpApi、用掉額度，平常不需要）：`SERPAPI_KEY=... python -m tracker.update --data /tmp/data`。
