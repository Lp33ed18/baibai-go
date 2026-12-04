# 第 11 區實作步驟

依據：[test_plan_v2_11.md](test_plan_v2_11.md)。狀態：還沒開始，等「好了，請開始」。

每一步做完都要有「怎麼確認」。每一階段都先寫測試，確認測試會失敗，才寫功能。

---

## 階段 0：開工前

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| 0-1 | 問使用者：目前還沒 commit 的長輩模式等改動，要先 commit 嗎？（建議先 commit，出問題比較好退回） | 使用者回覆 |
| 0-2 | 記下目前狀態：`verify.py`、`verify_v2.py` 兩個都 OK（2026-12-03 已確認） | 不用重跑 |

## 階段 A：後端測試先寫（先失敗）

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| A-1 | 新增 `tests_v2/test_v2_11_ux.py`，寫 API 測試：11-1～11-7、11-17 | `py_compile` 通過 |
| A-2 | 改 `tests_v2/test_v2_10_elder.py` 的 `test_suggest_times`（10-4）：「≥ 7 點」改成「≥ from」，走路改成檢查 `leave == from` | `py_compile` 通過 |
| A-3 | 只跑這兩個檔的 API 測試 | 新的和改過的都**失敗**，而且失敗原因是「功能還沒做」（例如沒有 `from`、`basis`、favicon 404），不是測試寫錯 |

## 階段 B：後端功能

### B-1 推薦時間（`baibaigo/transit.py` 的 `suggest`）
- 參數加 `start_time="HH:MM"`，取代寫死的 `hour=7`。
- 今天：起算時間不早於現在。已經開走的班次不收。
- 收集那天從起算時間以後的**全部**班次放進 `all`（上限 30 班，避免太慢）；`times` 取 `all` 的前 3 班。
- 回傳加 `from`。
- 走路：`{"kind":"walk","from","times":[{"leave":from,"arrive":from+走路分鐘,"walk_min"}]}`，不再寫死 08:00。
- 那天起算時間以後已經沒車：回傳走路，`note` 寫「這天 HH:MM 以後沒有公車了」。
- 注意：迴圈每次呼叫 `plan()` 會比較慢。改成直接用那天的時刻表算全部班次（`timetable` / `next_trip` 已經有現成的），不要一班一班重查。

### B-2 推薦 API（`baibaigo/server.py`、`baibaigo/recommend.py`）
- `RecommendIn` 加 `suggest_from: str | None`。
- 預設：今天＝現在（取到分鐘），其他天＝07:00。格式錯回 400。
- 沒給 `depart_at` 時，`depart_at` 改用 `suggest_date + suggest_from`，取代原本寫死的 07:00。這樣公車框也用同一個時間算（11-7）。
- `recommend()` 把 `suggest_from` 傳給 `transit.suggest`。
- 回傳加 `basis`：`{"depart_at","label","now"}`。
  - `label` 用 `when.label()` 產生，一定有星期幾。
  - 沒給時間時，`now: true`，`label` 為「現在出發，今天（…）下午4點30分」。

### B-3 分頁圖示（`baibaigo/server.py`、`static/index.html`）
- `GET /favicon.ico` 回一個 SVG（裡面是 🏮），`media_type="image/svg+xml"`。
- `index.html` 的 `<head>` 加 `<link rel="icon" href="data:image/svg+xml,...🏮...">`。

### B-4 確認

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| B-4a | `py_compile` 改過的 .py | 通過 |
| B-4b | 跑 A-3 那些 API 測試 | 全部通過 |
| B-4c | 跑 `tests_v2/test_v2_6_depart.py`、`test_v2_8_trip.py`、`test_v2_10_elder.py` 的 API 部分 | 舊的沒壞 |

## 階段 C：前端測試先寫（先失敗）

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| C-1 | 在 `test_v2_11_ux.py` 加瀏覽器測試：11-8～11-16 | `py_compile` 通過 |
| C-2 | 改 3-2（`test_v2_3_refresh.py`）：先按 `start-pick` 再點地圖，加「點完自動關掉」的檢查 | 同上 |
| C-3 | 改 8-6（`test_v2_8_trip.py` 的 `test_bus_nav_in_browser`）：點 `data-has-bus="1"` 的卡片 → `choose-bus` | 同上 |
| C-4 | 改 10-8（`test_young_suggest_time`）：填 13:00、檢查 `suggest_from`、`data-departure`、`suggest-more` | 同上 |
| C-5 | 跑上面這些瀏覽器測試 | 新的和改過的都**失敗**，原因是找不到新按鈕或新欄位 |

## 階段 D：前端功能（`static/app.js`、`index.html`、`style.css`）

### D-1 語音切換（第 5 件，先做，其他功能都會用到）
- 新增 `hush()`：馬上暫停 `audioEl`，`sayId += 1`。
- `say()` 開頭先呼叫 `hush()`，記下自己的 `id`。語音檔回來時，如果 `id !== sayId`（已經有更新的一句）就丟掉不播。
- 呼叫 `hush()` 的時機：
  - `go()` 換頁（包含 popstate 返回）
  - 長輩模式的每顆按鈕：對、不對、大按鈕、開始帶路、改用年輕人模式
  - `startRecording()` 開始錄音前
  - `selectResult()` 點卡片
- `window.__baibai.speaking = () => ({ playing: !!audioEl && !audioEl.paused, text: 正在唸的那句 })`

### D-2 出發時間（第 1、2 件）
- 「幫我推薦時間」時，`depart-time` 不再 disabled（`setDepartMode` 那行改掉）。
- 選今天時，時間欄預設填現在。選明天、後天預設 07:00。使用者自己改過就不覆蓋。
- 送出時帶 `suggest_from`。
- 推薦按鈕：
  - 加 `data-departure`。
  - 下面加 `suggest-more`「看這天全部班次 ›」，點了展開 `all`，每一班是 `suggest-all-item`，點了跟 `useSuggested` 一樣。
- 走路的推薦改寫成「走路不用等車，隨時可以出發；照 HH:MM 出發，大約 HH:MM 到」。
- 清單最上面加 `basis-line`：「以下用『{basis.label}』出發來算」。
- 長輩模式：
  - 只講「今天」時，送今天、不帶時間，後端自動從現在算。
  - 推薦唸的句子用回傳的第一班。

### D-3 改出發地點按鈕（第 3 件）
- 地圖右上角加 `start-pick`「📍 改出發地點」（只在清單頁顯示）。
- 狀態變數 `picking`：
  - 按下：`picking = true`，`aria-pressed="true"`，顯示提示「點地圖選新的出發地點」。
  - 再按一次：取消。
- `onMapClick()`：
  - 清單頁只有 `picking` 時才改起點，改完 `picking = false`。
  - 模擬走路時點地圖跳藍點，照舊不受影響。
- 起點選單的「在地圖上點一下」改成：選了就等於按下 `start-pick`。

### D-4 走路／搭公車兩顆大按鈕（第 4 件）
- 卡片：
  - 拿掉 `walk-nav`、`bus-nav` 小連結。
  - 有公車選項的卡片加 `data-has-bus="1"`。
- 路線頁上方加：
  - 「🚶 走路去（約 xx 分）」`choose-walk`。
  - 「🚌 搭公車去（約 xx 分）」`choose-bus`，只有有公車時才出現。
  - 建議的那顆加 `data-recommended="1"` 並加亮。
- `selectResult()` 點卡片：照舊畫走路路線（第 1 版測試要能直接按模擬走路），唸的句子改成「要走路去還是搭公車去？」。沒有公車時照舊唸第一句走路指示。
- 按 `choose-bus`：做原本 `bus-nav` 做的事（`startTrip`）。
- 按 `choose-walk`：停掉搭車行程，回到走路路線，唸第一句走路指示。
- 按「模擬走路」或「用手機定位帶路」：視為選走路，兩顆按鈕的選取狀態跟著變。
- 風險：第 2 版 5 區的重唸測試會數播放次數。改了點卡片時唸的句子之後，要確認那區照樣通過。

### D-5 確認

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| D-5a | 跑 C-5 那些瀏覽器測試 | 全部通過 |
| D-5b | 跑第 1 版 `tests/test_ui.py` 和第 2 版 2、4、5 區 | 舊的沒壞（點卡片 → 直接模擬走路、GPS、重唸都還能用） |

## 階段 E：收尾

| 步驟 | 做什麼 | 怎麼確認 |
|---|---|---|
| E-1 | `verify_v2.py` 加一區 `("test_v2_11_ux", "11 操作改善")`，一般模式最少 15 項，快速模式最少 6 項 | 跑 `verify_v2.py --quick` 會列出 11 區 |
| E-2 | `docs/acceptance_v2.md`：加 11-1～11-17；在 3-2、8-6、10-4、10-8 旁寫改了什麼、為什麼；介面約定加新的名稱 | 讀回檢查 |
| E-3 | `README.md`：功能說明補上推薦時間、改出發地點、走路／搭車選擇 | 讀回檢查 |
| E-4 | 完整跑 `python verify.py` 和 `python verify_v2.py`（在背景跑，分開跑，不要一起跑） | 兩個都印 OK |
| E-5 | 另派一個新的 agent 看一次 `app.js` 的改動（語音切換和地圖點擊這兩塊容易出錯） | 回報沒有問題，或有問題就修 |
| E-6 | 請使用者重開 `python app.py` 實際操作一次；commit 等使用者說 | 使用者確認 |

## 遇到問題時的規則

- 同一個方法試 2 次還是失敗，就停下來，寫下失敗原因，換方法或問使用者。
- 第 1 版測試絕對不改。第 2 版測試只改計畫裡列的 4 項，其他要改就先問。
- 如果 B-1 改成直接用時刻表算，結果跟原本 `plan()` 算的對不起來（例如等車時間不一樣），先停下來說明，不要硬調。
