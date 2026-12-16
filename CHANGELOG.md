# Changelog

格式參考 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本採 [SemVer](https://semver.org/lang/zh-TW/)。

## [0.1.0] - 2026-12-16
### Added
- 專案骨架：`VERSION`、`requirements.txt`（requests、pyyaml）、`requirements-dev.txt`（pytest）、`pytest.ini`、`.gitignore`。
- `config/routes.yml`：TPE ⇄ DAD（2027-05-13 去、05-18 回、只看直飛）的 1 人與 6 人兩個查詢；
  `price_basis`、`target_price` 先留空，等 V1–V5 實測。
- `tracker/client.py`：SerpApi Google Flights client，只送 PLAN §1 的參數。
  - 金鑰只從環境變數 `SERPAPI_KEY` 讀。
  - 逾時 60 秒；重試次數可設定，預設 1 次，只重試逾時、連線失敗與 HTTP 5xx。
  - API 回傳 `error`、非 200、非 JSON、`search_metadata.status` 不是 Success 都算錯誤，不重試。
  - 例外：HTTP 200、`search_metadata.status` 是 Success，而且 `error` 含「hasn't returned any results」，
    視為查無結果（查無直飛），不算錯誤（`is_no_results()`）。
  - 錯誤訊息去掉所有網址與金鑰，也不串接原始例外（避免 traceback 帶出含金鑰的網址）。
- `tracker/probe.py` 與 `.github/workflows/probe.yml`：只能手動執行的查價，每次最多 3 個請求、不重試
  （1 人、6 人、用 1 人結果最便宜航班的 `departure_token` 查回程）。結果寫進 Actions 的 Step Summary；
  去程與回程表都列 price 原始值，不做口徑判斷。查無直飛（含 API 回應查無結果，去程與回程都適用）
  或沒有 `departure_token` 照實寫出並繼續往下跑；其他 API 錯誤讓工作失敗。
- `.github/workflows/test.yml`：PR 與推送到 main 時用 Python 3.12 跑 pytest，不使用 secrets。
- 測試：client、probe（含 1 人、6 人、回程查無結果，status 為 Success 但其他 error 仍失敗，回程 price）、
  workflow 設定、VERSION/CHANGELOG；全部用自編假資料，測試期間封鎖網路。
