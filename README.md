# flight-price-tracker

機票價格追蹤：GitHub Actions 定時用 SerpApi（Google Flights）查價，記錄走勢、降價時通知。
規格見 [`docs/PLAN.md`](docs/PLAN.md)，代理人規則見 [`AGENTS.md`](AGENTS.md)。

目前是 0.1.0（PLAN §8 的 PR1）：只有骨架、API client 與手動查價 `probe`，還沒有排程、資料與網站。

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
