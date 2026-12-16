# Changelog

格式參考 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本採 [SemVer](https://semver.org/lang/zh-TW/)。

## [0.3.0] - 2026-12-16
### Added
- `site/`：手機網站（PWA），純 HTML/CSS/JS、不用 build、手機優先、繁體中文（PLAN §6）。
  - 首頁：最低每人價（航空、航班、時間）、星宇每人價、6 人總價、6 人查詢比 1 人查詢每人貴多少、
    最後更新時間（台灣時間）。
  - 走勢圖：「全部最低」與「星宇」兩條線，可切換 1 人／6 人，縱軸一律是每人來回價，資料來自
    `observations.csv`。圖是自己畫的 SVG，不用圖表套件與 CDN。
  - Google 歷史價格圖：只在該查詢有 `price_history` 時顯示，與走勢圖分開，註明來源與「不是星宇」，標出最低、最高與日期。
  - 航班列表（航空、航班、去程起降時間〔當地時間〕、每人價、總價，依價格排序）與固定提醒。
  - 特殊情況：查無直飛（文字＋圖上斷線，不畫成 0、不沿用舊價）、這次沒有星宇、`suspect` 點紅圈標記、
    超過 36 小時沒更新的警告、只有一筆資料、`price_basis` 不是 `total`／`per_person` 時顯示「價格口徑未確認」。
  - 外部文字一律用 `textContent` 寫入；`robots noindex`；不含姓名或其他個資。
- PWA：`manifest.webmanifest`、service worker（`sw.js`、`sw-lib.js`，參考 pc-price-tracker）：
  資料先從網路抓，失敗或 4 秒沒回應才用快取，並標示「離線資料」；頁面檔案先用快取、背景更新。
  快取名稱 `fpt-v{VERSION}` 由 pages.yml 部署時寫入。
- `scripts/make_icons.py`：重新設計的圖示（飛機＋下降的價格線），產生 192、512、512 maskable 與 180 的 apple-touch-icon。
- `.github/workflows/pages.yml`：`site/` 變更推到 main、`fetch` 成功後、手動執行時部署到 GitHub Pages；
  只部署 `site/` 與 `latest.json`、`insights.json`、`observations.csv`（不含 `usage.json`）；
  permissions 只有 `contents: read`、`pages: write`、`id-token: write`。`fetch.yml` 不變。
- 測試（自編假資料 `tests/fixtures/site/`）：換算與圖表資料整理、第 4 點的所有特殊情況、service worker、
  PWA 檔案、網站靜態檢查（無 innerHTML、noindex、無個資、CDN 規則）、pages workflow 設定與組裝腳本。
  `tests/js/` 由 pytest 以 Node 執行。

### Changed
- `requirements-dev.txt`：加 `pillow`（只給圖示腳本用）。
- `docs/PLAN.md` §6、§8，`README.md`：網站說明、上線順序、Android 與 iPhone 加到主畫面的方法。

## [0.2.0] - 2026-12-16
### Added
- `tracker/parse.py`：把 SerpApi 來回查詢的回應解析成直飛去程航班（best_flights + other_flights，依價格排序）。
  - 只收 1 個航段的選項；多段選項、沒有價格的選項略過並寫進 log。有直飛但全部沒有價格、
    缺 best_flights 與 other_flights、價格不是正整數、航段缺欄位都算格式不符（工作失敗）。
  - 同一查詢中同一航班重複出現時，保留 price 最低的那一筆，並在 log 註明保留與捨棄的價格。
  - 巢狀欄位（`search_metadata`、`price_insights`、選項、航段、`departure_airport`、`arrival_airport`）
    不是物件時一律丟 `ParseError`，不會出現 `AttributeError`。缺少 `price_insights` 仍不算失敗。
  - 「hasn't returned any results」或兩個列表都是空的 → `no_nonstop`。
  - `per_person()`：`price_basis: total` 時 price_raw ÷ adults，四捨五入到整數（.5 進位，不用銀行家捨入）。
- `tracker/update.py`：排程查價與寫入 `data/`。
  - `observations.csv`（PLAN §3 欄位，另加 `status`、`suspect`）、`latest.json`、`insights.json`、`usage.json`。
  - 查無直飛記一列、價格留空；同一查詢同一航班比上一次記錄變動超過 40% 標 `suspect`，照樣記錄。
  - 兩個查詢都成功才寫價格資料；任一失敗就停止（不送後面的查詢），只更新 `usage.json`，exit 1。
  - 開始查詢後，不論發生哪種例外，都先把已發出的請求數寫進 `usage.json` 再讓工作失敗，價格資料不變。
    未預期的例外只記錄例外類型，不印內容（避免帶出網址或金鑰）。
  - 額度：每個請求（含重試）計入當月（台灣時間）`usage.json`；查詢前先確認最壞情況（4 次）不會超過 230，
    會超過就不查、exit 1；client 另有硬上限，不會超過剩餘額度。
  - `purchased: true` 或台灣日期已到出發日：不發請求，exit 0。
  - 結果寫進 `GITHUB_OUTPUT`（`result`、`fetched`）與 Step Summary；log 不含金鑰與網址。
- `.github/workflows/fetch.yml`：cron `43 0,12 * * *` 加手動執行；permissions 只有 `contents: write`、
  `issues: write`；concurrency 同時只跑一個；`SERPAPI_KEY` 只給查價步驟；只 commit `data/`
  （查價失敗時也 commit `usage.json`）；失敗時開啟或更新 `fetch-broken` Issue，下一次查詢成功時自動關閉。
- 測試：parser、1 人與 6 人換算、查無直飛、第二個查詢失敗時價格資料不變、40% 門檻、額度上限、
  台灣時間跨月歸零、已購票、出發日已到、缺 price_insights、連續執行兩次累加、fetch workflow 設定；
  同航班重複（先貴後便宜、先便宜後貴）都留最低價、`departure_airport` 是字串與查詢途中發生未預期例外時
  工作失敗、價格資料不變、`usage.json` 有計入且 log 不含金鑰。

### Changed
- `config/routes.yml`：`price_basis: total`（全部乘客的來回總價），依 2026-12-16 實測結果。
- `docs/PLAN.md`：寫入 V1–V5 實測結論、資料欄位與防呆細節；原 PR2、PR3 合併為 PR2（0.2.0），
  後面改成 PR3 網站（0.3.0）、PR4 通知（0.4.0）；repo 改公開的時間點改為 PR3。
- `AGENTS.md`：公開時間點改為 PR3，額度與 V1–V5 的說明同步更新。
- `README.md`：加上排程查價與 data/ 的說明。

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
