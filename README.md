# flight-price-tracker

機票價格追蹤：GitHub Actions 定時用 SerpApi（Google Flights）查價，記錄走勢、降價時通知。
規格見 [`docs/PLAN.md`](docs/PLAN.md)，代理人規則見 [`AGENTS.md`](AGENTS.md)。

目前是 0.6.0（PLAN §8 的 PR6）：手動查價 `probe`、每日排程查價 `fetch` 與 `data/` 紀錄、手機網站（GitHub Pages、可加到主畫面），加上 ntfy 降價推播。

## 開發

需要 Python 3.12。

```sh
pip install -r requirements-dev.txt
pytest                      # 測試不連網、不呼叫 SerpApi
```

網站的 JavaScript 測試在 `tests/js/`，`pytest` 會用 Node 執行（`node --test tests/js/*.test.js`）；本機沒有 Node 時跳過，CI 一定會跑。
網站圖示由 `python scripts/make_icons.py` 產生（需要 Pillow，已列在 `requirements-dev.txt`）。

本機看網站：把 `site/` 和三個資料檔放在同一個資料夾再開本機伺服器，例如

```sh
mkdir -p /tmp/site/data && cp -R site/. /tmp/site/ && cp data/latest.json data/insights.json data/observations.csv /tmp/site/data/
python -m http.server 8000 -d /tmp/site   # 開 http://localhost:8000/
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

`.github/workflows/fetch.yml` 每天跑 2 次（UTC `43 0,12 * * *`，預定台灣 08:43、20:43）。GitHub 排程不準時，
2026-12-17～12-22 實際晚了 4.6～8.6 小時，約在 14:00 前後與凌晨 1～5 點執行。也可以手動按「Actions」→「fetch」→「Run workflow」（會用掉額度）。每次查 1 人與 6 人兩個查詢，結果寫進 `data/`：

| 檔案 | 內容 |
|---|---|
| `data/observations.csv` | 每次查詢、每個直飛去程航班一列。查無直飛也記一列（`status=no_nonstop`，價格留空）。變動超過 40% 標 `suspect=true` |
| `data/latest.json` | 最新一次成功查詢的狀態（給網站讀）。停查後多一個 `stopped`（`purchased` 或 `departed`），網站據此顯示「已停止追蹤」 |
| `data/insights.json` | Google 提供的價格資訊（`price_level`、`typical_price_range`、`price_history`），與自己的紀錄分開 |
| `data/usage.json` | 當月（台灣時間）已用請求次數，含重試 |
| `data/alert_state.json` | 推播狀態（連續失敗次數、各規則上次通知的價格＝新低的基準價），不含主題、不部署 |

- 價格口徑：`price` 是全部乘客的來回總價（`config/routes.yml` 的 `price_basis: total`），
  每人價 = 總價 ÷ 人數，四捨五入到整數。
- 兩個查詢都成功才寫價格資料。任一失敗：價格資料不變、只更新 `usage.json`、工作失敗，並開啟或更新
  標籤 `fetch-broken` 的 Issue；下一次查詢成功時自動關閉。
- 額度：查詢前先確認本次最多 4 個請求不會讓當月超過 230 次，會超過就不查並開 Issue。
- 購票後把 `config/routes.yml` 的 `purchased` 改成 `true`，或台灣日期到出發日當天起，排程就不再發請求，網站改寫「已購票，停止追蹤」。
- 排程用到的 secret：`SERPAPI_KEY` 只在查價那一步使用；`NTFY_TOPIC`、`NTFY_SERVER` 只在通知那一步使用。

本機試跑（會呼叫 SerpApi、用掉額度，平常不需要）：`SERPAPI_KEY=... python -m tracker.update --data /tmp/data`。

## 降價推播（ntfy）

`fetch` 查價之後、commit 之前執行 `python -m tracker.notify`（查價失敗也會執行），符合規則就用
[ntfy](https://ntfy.sh) 推一則通知到手機，同次的多項合併成一則，點通知會開網站。規則（PLAN §5）：

- 一律用 6 人查詢的每人價。`price_basis` 未確認、已購票或到出發日時不發價格通知。
- **新低**：追蹤滿 7 天後，比基準價低 3% 以上。基準價一開始是前 7 天的最低每人價，成功通知後改成那次的價格，只降不升；
  所以連續小跌累積到 3% 也會通知，反彈後再跌回同價不會重複通知。
- **航空降價**：每家航空各自看，追蹤滿 7 天後，比它自己過去 7 天的中位數低 5% 以上。
- **目標價**：`config/routes.yml` 的 `target_price`（每人價）有填才檢查，低於或等於就通知，不必等 7 天。
- 這次的點標 `suspect` 就不通知，也不改基準價；首週最低與中位數不算 `suspect` 的點。
- 航空降價（各航空分開記）與目標價通知過後，要比上次通知價再低 3% 以上，或價格回到門檻以上又再次觸發，才再通知。
- 送出失敗或沒設定 `NTFY_TOPIC` 都不算通知過，下次仍成立就補送。
- **抓取中斷**：查價連續失敗 2 次（額度不足也算）通知一次，恢復後再通知一次。
- **夜間不打擾**：23:00～08:00 查到的通知由 ntfy 保留，早上 8 點才送到手機。訊息裡的「查價時間」是實際查到價格的時間。
- 同一航班符合多條規則時算一項，列出每個原因。

通知沒送出不影響資料 commit，也不會讓 `fetch` 失敗。沒設定 `NTFY_TOPIC` 時直接略過。

### 設定步驟

1. 手機安裝 ntfy App（Android：Google Play 或 F-Droid；iPhone：App Store），按「+」訂閱一個主題。
   主題名稱就是密碼，請用別人猜不到的長字串，不要寫進 repo、網站或任何公開的地方。
   沿用 pc-price-tracker 的主題也可以，手機就不用重新訂閱。
2. repo 的 Settings → Secrets and variables → Actions → New repository secret：
   - `NTFY_TOPIC`：第 1 步的主題名稱（必要）。
   - `NTFY_SERVER`：只有自架 ntfy 伺服器才要填，例如 `https://ntfy.example.com`；不填就用 `https://ntfy.sh`。
3. 「Actions」→「ntfy-test」→「Run workflow」，手機應該馬上收到「機票追蹤：測試通知」，約 1 分鐘後再收到「機票追蹤：延後測試」。
   沒設定 `NTFY_TOPIC` 或送不出去時，這個工作會失敗，錯誤訊息寫原因（不會顯示主題）。

## 手機網站（GitHub Pages）

`site/` 是純 HTML/CSS/JS 的手機網站（不用 build），由 `.github/workflows/pages.yml` 部署到 GitHub Pages：

- 整頁預設是 6 人一起訂的價格，上方可切換「1 人」，選擇會記住。
- 目前最低：每人價、6 人總價、漲跌、在 Google 一般區間的位置。漲跌是和 7 天前比（紀錄不滿 7 天就和第一次比），畫面寫明比哪一天。
- 走勢圖：「最低」與「星宇」兩條線，縱軸一律是每人來回價（`observations.csv`）。點圖或左右滑可看每次的價格。
- 直飛航班：每人價、總價、漲跌。6 人一起訂比 1 人查詢每人貴 1% 以上時，提示「拆開訂可能較省」。
- Google 歷史價格圖：Google 的「所有航空最低價」，不是星宇；Google 只提供 1 人票價的歷史。
- 固定提醒：查詢價不等於結帳價；廉航行李、選位、刷卡手續費可能另計；回程航班未顯示。
- 查無直飛時圖上斷線、不畫成 0；超過 36 小時沒更新會顯示警告；停查後改寫「已停止追蹤」。
- 打開時先顯示手機上次存下的資料，再換成最新的；切回 App 超過 10 分鐘會自動更新。網路 4 秒沒回應或離線時標示「離線資料」。

部署時機：`site/` 或 `VERSION` 變更推到 `main`、`fetch` 成功之後、手動執行。只部署 `site/` 與
`data/latest.json`、`data/insights.json`、`data/observations.csv`，`usage.json`、`alert_state.json` 不公開。部署第一次失敗時等 30 秒再試一次。頁面有 `noindex`，搜尋引擎不收錄。

### 上線順序

1. 合併這個 PR。
2. 把 repo 改成公開（Settings → General → Danger Zone → Change visibility）。免費方案的 Pages 只能用在公開 repo。
3. Settings → Pages，Source 選「GitHub Actions」。
4. 手動執行 pages：「Actions」→「pages」→「Run workflow」。完成後網址會出現在那次執行的頁面（`deploy` 工作）。

在第 3 步之前，`fetch` 成功後自動觸發的 pages 會失敗（Pages 還沒啟用），不影響查價，完成第 3、4 步後就正常。

### 加到手機主畫面

- Android（Chrome）：打開網站 → 右上角「⋮」→「安裝應用程式」（或「加到主畫面」）→「安裝」。
- iPhone（Safari）：打開網站 → 下方「分享」按鈕 →「加入主畫面」→「新增」。要用 Safari 開，其他瀏覽器可能沒有這個選項。

加到主畫面後會像 App 一樣全螢幕開啟；沒有網路時會顯示上次存下的資料。
