# Changelog

格式參考 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本採 [SemVer](https://semver.org/lang/zh-TW/)。

## [0.6.0] - 2026-12-22
### Added
- 漲跌：目前最低與每個航班都寫出和 7 天前比貴或便宜多少（紀錄不滿 7 天時和第一次比），並寫明比哪一天。
- Google 一般區間：顯示目前價格在區間的位置，低於或高於區間時用文字寫明。資料原本就有抓，0.4.0 沒有顯示。
- 走勢圖與 Google 歷史圖可以點、左右滑或用方向鍵，看每一次的時間與價格。
- 拆單提示：6 人一起訂比 1 人查詢每人貴 1% 以上的航班，寫出 1 人查詢的價格。
- 停查說明：已購票或到出發日後，`latest.json` 記一次 `stopped`，網站寫「已停止追蹤」。以前 36 小時後會一直警告「排程查價可能出了問題」。
- 標題寫出城市、星期、幾天後出發、多久前更新。

### Changed
- 整頁預設改成 6 人一起訂的價格，切換鈕控制整頁。以前大字是 1 人票價，切換只影響圖表與航班。
- 看 6 人時也顯示 Google 歷史價格（標明是 1 人票價），以前整塊會消失。
- 載入：先顯示手機存下的資料，三個檔案同時抓。以前依序抓，網路沒回應時畫面空白約 8 秒。
- 切回 App、恢復連線或一直開著時，距離上次成功載入超過 10 分鐘就自動更新。以前要手動重新整理。
- 圖例只在圖上有可疑點或斷線時才出現；同一天抵達的航班不重複寫日期。

### Fixed
- 深色模式選中的按鈕，文字對比由 2.35 提高到 4.5 以上。
- `tests/js/sw.test.js` 靠時間差的測試改成手動觸發，不再因 GitHub 機器忙碌而誤報（2026-12-16 發生過一次）。

### Removed
- 「6 人查詢比 1 人查詢」那一格：只比最便宜的航班，會看不出星宇、華航的差距。改由每個航班的拆單提示表示。

## [0.5.0] - 2026-12-22
### Added
- 航空降價規則：每家航空各自比自己過去 7 天的中位數，低 5% 以上就通知（滿 7 天才開始）。0.4.0 只看「全部最低」與星宇，
  長榮、華航大降價不會通知，虎航也要比首週最低再低 3% 才會。通知紀錄各航空分開記（`…:airline_drop:IT`）。
- 夜間不打擾：台灣時間 23:00～08:00 產生的通知用 ntfy 的 `delay` 欄位指定早上 8 點送達。排程實際常落在凌晨 1～5 點。
- 訊息加上查價時間；補送先前沒送出的通知時，看得出是哪一次的價格。
- `ntfy-test` 改送兩則：一則馬上到，一則約 1 分鐘後到，確認延後送達可用。

### Changed
- 同一航班符合多條規則時算一項，列出每個原因（以前會寫成「降價 2 項」）；多個航班依每人價由低到高排列。
- 「星宇降價」規則併入航空降價。0.4.0 留下的星宇通知紀錄會自動轉過去，不會重複通知。
- `docs/PLAN.md` §1、§5、§8，`README.md`，`fetch.yml` 註解：寫明排程的實際執行時間與新規則。`fetch.yml` 的步驟與排程不變。

## [0.4.0] - 2026-12-16
### Added
- `tracker/notify.py`：ntfy 降價推播（PLAN §5），`fetch` 查價之後、commit 之前執行，查價失敗也執行。
  - 一律用 6 人查詢的每人價：新低（滿 7 天、比基準價低 3% 以上）、星宇降價（滿 7 天、比過去 7 天中位數低 5% 以上）、
    目標價（`target_price` 有填才檢查，低於或等於就通知，不必等 7 天）。
  - 新低的基準價：一開始是前 7 天非 `suspect` 的最低每人價（沒有就用之後第一個可用的點），只有成功送出後才改成那次的價格，
    只降不升；連續小跌累積到 3% 會通知，反彈後再跌回同價不重複通知。訊息寫明比「追蹤首週最低」或「上次通知價」低多少。
  - 這次的點為 `suspect` 不通知、不改基準價；首週最低與中位數排除這次的點和所有 `suspect` 的點。
  - 不重複通知（取代原本的 24 小時規則）：星宇降價與目標價通知過後，要比上次通知價再低 3% 以上，
    或價格曾回到門檻以上又再次觸發，才再通知。送出失敗或沒設定 `NTFY_TOPIC` 不算通知過，下次補送；價格已不成立就取消。
  - 抓取連續失敗 2 次（額度不足也算）通知一次，恢復後再通知一次；已購票或到出發日停查不算失敗。
  - 同次多項合併成一則，含航空、航班、每人價、6 人總價、觸發原因與差距、「查詢價不等於結帳價」，點擊開啟網站。
  - `price_basis` 未確認時不發價格通知。狀態存 `data/alert_state.json`，不含主題、不部署。
  - `NTFY_TOPIC`、`NTFY_SERVER`（預設 ntfy.sh）只從環境變數讀取；主題放在 JSON 內容、不放網址；
    log 不出現主題、伺服器網址或回應內容；沒設定 `NTFY_TOPIC` 就略過，不算失敗；任何錯誤都不讓工作失敗。
- `.github/workflows/ntfy-test.yml`：只能手動執行，送一則測試通知；沒設定 `NTFY_TOPIC` 或送出失敗時工作失敗並說明原因。`contents: read`。
- 測試（自編假資料、不連網）：通知規則與狀態的各種情況、log 與狀態檔不含主題、workflow 設定、走勢圖圓點規則。

### Changed
- `fetch.yml`：查價後、commit 前加「Notify (ntfy)」步驟（`!cancelled()`、`continue-on-error`），`NTFY_*` secrets 只給這一步。
- `pages.yml`：`deploy-pages` 第一次失敗時等 30 秒重試一次，仍失敗才算失敗。
- 網站：圖例「×」與文字對齊、不換行；走勢圖超過 60 個點時不畫一般圓點，只留 `suspect` 與最新一點（線的孤立點也保留），星宇維持虛線。
- `docs/PLAN.md` §5、§6、§8，`README.md`：通知規則與 ntfy 設定步驟。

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
